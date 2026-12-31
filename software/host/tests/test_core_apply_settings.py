"""``ApplySettings`` (issue #427): a group of controller settings, only while the strobe is not
armed, with one answer for each value."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

import pytest
from core_rig import BOOT, Rig, make_hello, relation, reply
from test_core_controls import jsonl

from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.core import (
    APPLY_ARMED_TEXT,
    APPLY_RESTART_TEXT,
    APPLY_UNCONFIRMED_TEXT,
    RELEASED_SETTINGS_TEXT,
    apply_settings,
)
from flopshot.core.settings_rules import NOT_KNOWN_TEXT
from flopshot.link.client import ClockMeasured, ControllerRestart, LinkError
from flopshot.sim import settings as cfg


def apply(rig: Rig, **values: Any) -> out.SettingsApplied:
    n = len(rig.of(out.SettingsApplied))
    rig.link.commands.clear()
    rig.core.handle(cmd.ApplySettings(values))
    rig.run_jobs()
    answers = rig.of(out.SettingsApplied)
    assert len(answers) == n + 1  # one answer for each command
    return answers[-1]


def states(answer: out.SettingsApplied) -> dict[str, str]:
    return {o.name: o.state for o in answer.outcomes}


def ready_rig(tmp_path: Path) -> Rig:
    rig = Rig(tmp_path)
    rig.ready()
    assert not rig.core.arm.armed and not rig.core.arm.unconfirmed
    return rig


def test_only_the_differences_go_and_the_session_keeps_them(tmp_path: Path) -> None:
    rig = ready_rig(tmp_path)
    answer = apply(rig, flash_count=4, flash_width_us=12, radar_threshold=8.5, lockout_ms=700)
    assert answer.ok and answer.text == "" and set(states(answer).values()) == {"set"}
    # Only 'get' and 'set' go; a value that the controller has already does not go.
    assert rig.link.commands == [
        "get",
        "set flash_count 4",
        "set radar_threshold 8.5",
        "set lockout_ms 700",
        "get",
    ]
    settings = rig.of(out.ControllerSettings)[-1]
    assert settings.values["flash_count"] == 4 and settings.ranges["flash_count"]["max"] == 16
    assert {e["name"]: e["new"] for e in jsonl(rig, "settings")} == {
        "flash_count": 4,
        "radar_threshold": 8.5,
        "lockout_ms": 700,
    }
    # Design 7.2 step 4: a restart in the session does not lose them.
    rig.link.settings = cfg.default_settings()
    rig.core.handle(ControllerRestart(rig.clock.now_ns(), BOOT, 9, make_hello(9), 1))
    rig.run_jobs()
    assert rig.link.settings["flash_count"] == 4 and rig.link.settings["lockout_ms"] == 700


def test_a_value_out_of_the_range_is_named_and_not_sent(tmp_path: Path) -> None:
    rig = ready_rig(tmp_path)
    answer = apply(rig, flash_width_us=41, arm=30, lockout_ms=700)
    assert not answer.ok
    texts = {o.name: (o.state, o.text) for o in answer.outcomes}
    assert texts == {
        "flash_width_us": ("not_sent", "41 is out of the range 1 to 40"),
        "arm": ("not_sent", NOT_KNOWN_TEXT),
        "lockout_ms": ("set", ""),
    }
    assert rig.link.commands == ["get", "set lockout_ms 700", "get"]


def test_a_refusal_is_reported_and_the_others_continue(tmp_path: Path) -> None:
    rig = ready_rig(tmp_path)
    rig.link.replies["set mic_wait_ms 60"] = reply("set", ok=False, text="Refused: no.")
    answer = apply(rig, mic_wait_ms=60, lockout_ms=700)
    assert [(o.name, o.state, o.text) for o in answer.outcomes] == [
        ("mic_wait_ms", "refused", "Refused: no."),
        ("lockout_ms", "set", ""),
    ]
    assert not answer.ok and rig.core.session_settings["mic_wait_ms"] == 200


@pytest.mark.parametrize("mode", ["normal", "bench"])
def test_an_armed_strobe_refuses_the_apply(tmp_path: Path, mode: str) -> None:
    rig = ready_rig(tmp_path)
    rig.state_ready(mode=mode)
    answer = apply(rig, flash_count=4)
    assert not answer.ok and answer.text == APPLY_ARMED_TEXT
    assert states(answer) == {"flash_count": "not_sent"}
    assert rig.link.commands == []


def test_an_arm_command_in_the_queue_refuses_the_apply(tmp_path: Path) -> None:
    rig = ready_rig(tmp_path)
    rig.core.handle(cmd.Ready())  # its job did not run yet
    rig.core.handle(cmd.ApplySettings({"flash_count": 4}))
    assert rig.of(out.SettingsApplied)[-1].text == APPLY_ARMED_TEXT


def test_an_arm_that_comes_before_the_job_stops_it(tmp_path: Path) -> None:
    """The core accepts the command in IDLE; the user pushes R before the job runs."""
    rig = ready_rig(tmp_path)
    rig.link.commands.clear()
    rig.core.handle(cmd.ApplySettings({"flash_count": 4}))
    rig.core.handle(cmd.Ready())
    rig.run_jobs()
    (answer,) = rig.of(out.SettingsApplied)
    assert answer.text == APPLY_ARMED_TEXT and states(answer) == {"flash_count": "not_sent"}
    assert not [c for c in rig.link.commands if c.startswith("set flash")]


def test_before_the_stop_of_the_session_start_is_confirmed(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    rig.link.replies["stop"] = LinkError("no ack")
    rig.ready()
    assert rig.core.arm.unconfirmed
    assert apply(rig, flash_count=4).text == APPLY_UNCONFIRMED_TEXT


def test_without_a_link(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    answer = apply(rig, flash_count=4)
    assert "not connected" in answer.text and rig.link.commands == []


def test_get_without_an_answer(tmp_path: Path) -> None:
    rig = ready_rig(tmp_path)
    rig.link.replies["get"] = LinkError("no ack")
    answer = apply(rig, flash_count=4)
    assert "no ack" in answer.text and states(answer) == {"flash_count": "not_sent"}
    assert rig.link.commands == ["get"]


def test_a_set_without_an_answer_stops_the_others(tmp_path: Path) -> None:
    """The last 'get' tells if the controller took the value."""
    rig = ready_rig(tmp_path)
    rig.link.replies["set mic_wait_ms 60"] = LinkError("no ack")
    answer = apply(rig, mic_wait_ms=60, lockout_ms=700)
    assert states(answer) == {"mic_wait_ms": "refused", "lockout_ms": "not_sent"}
    assert "No answer to 'set mic_wait_ms 60'" in answer.text
    rig.link.settings["mic_wait_ms"] = 60  # taken, only the answer was lost

    class Lost:
        """The controller takes the value, but its answer is lost."""

        def request(self, command: str, timeout: float | None = None) -> Any:
            if command == "set lockout_ms 700":
                rig.link.settings["lockout_ms"] = 700
                raise LinkError("no ack")
            return rig.link.request(command, timeout)

    result = apply_settings(
        Lost(),  # type: ignore[arg-type]
        {"mic_wait_ms": 60, "lockout_ms": 700},
        lambda: "",
        threading.Lock(),
    )
    assert [o.state for o in result.outcomes] == ["set", "set"] and result.stopped == ""


def test_an_arm_stops_the_job_between_two_values(tmp_path: Path) -> None:
    """``cancel`` is examined before each ``set``, with the lock of the arm job held."""
    rig = ready_rig(tmp_path)
    lock = threading.Lock()
    sent: list[str] = []

    def cancel() -> str:
        assert lock.locked()
        return "armed" if any(c.startswith("set") for c in sent) else ""

    class Recorder:
        def request(self, command: str, timeout: float | None = None) -> Any:
            assert lock.locked() == command.startswith("set")
            sent.append(command)
            return rig.link.request(command, timeout)

    result = apply_settings(
        Recorder(),  # type: ignore[arg-type]
        {"mic_wait_ms": 60, "lockout_ms": 700, "radar_blocks": 4},
        cancel,
        lock,
    )
    assert sent == ["get", "set mic_wait_ms 60", "get"]
    assert [o.state for o in result.outcomes] == ["set", "not_sent", "not_sent"]
    assert result.stopped == "armed" and result.after["mic_wait_ms"] == 60


# ----- a restart of the controller (review of pull request #467, finding 2) ----------------------


def restart(rig: Rig, boot: int = 9) -> None:
    """The controller restarts: it has its defaults, and the core gets the new ``boot``."""
    rig.link.settings = cfg.default_settings()
    rig.core.handle(ControllerRestart(rig.clock.now_ns(), BOOT, boot, make_hello(boot), 1))


def assert_the_old_session_values(rig: Rig) -> None:
    """The controller, the session and the windows have the same values: those of before."""
    assert rig.core.session_settings["lockout_ms"] == rig.link.settings["lockout_ms"] == 650
    assert rig.core.session_settings["radar_blocks"] == rig.link.settings["radar_blocks"] == 3
    assert rig.of(out.ControllerSettings)[-1].values == rig.link.settings


def test_a_restart_before_the_job_stops_the_apply(tmp_path: Path) -> None:
    rig = ready_rig(tmp_path)
    assert apply(rig, lockout_ms=650).ok  # a value of the session that is not the default
    rig.link.commands.clear()
    rig.core.handle(cmd.ApplySettings({"lockout_ms": 700, "radar_blocks": 5}))
    restart(rig)
    rig.run_jobs()
    answer = rig.of(out.SettingsApplied)[-1]
    assert not answer.ok and answer.text == APPLY_RESTART_TEXT and not answer.values_known
    assert states(answer) == {"lockout_ms": "not_known", "radar_blocks": "not_known"}
    assert [c for c in rig.link.commands if c.startswith("set")] == ["set lockout_ms 650"]
    assert_the_old_session_values(rig)


@pytest.mark.parametrize("at", ["the first set", "the last get"])
def test_a_restart_during_the_job(tmp_path: Path, at: str) -> None:
    rig = ready_rig(tmp_path)
    assert apply(rig, lockout_ms=650).ok
    inner, done = rig.link.request, []

    def request(command: str, timeout: float | None = None) -> Any:
        answer = inner(command, timeout)
        now = command.startswith("set") if at == "the first set" else rig.link.commands[2:]
        if now and not done:
            done.append(command)
            restart(rig)
        return answer

    rig.link.request = request  # type: ignore[method-assign]
    answer = apply(rig, lockout_ms=700, radar_blocks=5, flash_width_us=41)
    assert done and answer.text == APPLY_RESTART_TEXT and not answer.values_known
    assert states(answer) == {
        "lockout_ms": "not_known",
        "radar_blocks": "not_known",
        "flash_width_us": "not_sent",  # out of its range: this result does not change
    }
    if at == "the first set":
        assert "set radar_blocks 5" not in rig.link.commands
    assert_the_old_session_values(rig)


def failed_restore(tmp_path: Path) -> Rig:
    """A restart, and the first try to send the session values again failed."""
    rig = ready_rig(tmp_path)
    assert apply(rig, lockout_ms=650).ok
    rig.link.replies["get"] = LinkError("no ack")
    restart(rig)
    rig.run_jobs()
    del rig.link.replies["get"]
    return rig


@pytest.mark.parametrize("change", ["apply", "change"])
@pytest.mark.parametrize("late", [False, True])
def test_the_second_try_of_the_restore_keeps_a_new_value(
    tmp_path: Path, change: str, late: bool
) -> None:
    """The restore uses the session values of the time when it runs. ``late``: its job runs
    before the core has the result of the change (the two jobs are in the queue together)."""
    rig = failed_restore(tmp_path)
    command = (
        cmd.ApplySettings({"lockout_ms": 700})
        if change == "apply"
        else cmd.ChangeSetting("lockout_ms", 700)
    )
    rig.core.handle(command)
    if not late:
        rig.run_jobs()
    rig.core.handle(ClockMeasured(rig.clock.now_ns(), relation(9, 0, rig.clock.now_ns())))
    if late:
        for done in rig.link_jobs.run():
            rig.core.handle(done)
    rig.run_jobs()
    assert rig.core.session_settings["lockout_ms"] == rig.link.settings["lockout_ms"] == 700
    assert rig.of(out.ControllerSettings)[-1].values == rig.link.settings


# ----- a result that is not known (findings 3 and 6) ---------------------------------------------


def test_no_answer_to_the_set_and_to_the_last_get(tmp_path: Path) -> None:
    """The controller possibly took the value: the state is not "refused"."""
    rig = ready_rig(tmp_path)
    inner = rig.link.request

    def request(command: str, timeout: float | None = None) -> Any:
        answer = inner(command, timeout)  # the controller takes it, then the link is lost
        if command.startswith("set radar_blocks"):
            rig.link.replies["get"] = LinkError("no link")
            raise LinkError("no ack")
        return answer

    rig.link.request = request  # type: ignore[method-assign]
    n = len(rig.of(out.ControllerSettings))
    answer = apply(rig, flash_count=4, radar_blocks=5, lockout_ms=700)
    assert states(answer) == {
        "flash_count": "set",
        "radar_blocks": "not_known",
        "lockout_ms": "not_sent",
    }
    text = answer.outcomes[1].text
    assert "No answer to 'set radar_blocks 5'" in text and "possibly took the value" in text
    assert not answer.ok and not answer.values_known
    assert len(rig.of(out.ControllerSettings)) == n


# ----- the checks of the core (finding 10) -------------------------------------------------------


def test_the_core_gives_the_lock_of_the_arm_job_to_the_apply(tmp_path: Path) -> None:
    rig = ready_rig(tmp_path)
    inner, held = rig.link.request, []

    def request(command: str, timeout: float | None = None) -> Any:
        if command.startswith("set"):
            held.append(rig.core.tee.firmware_lock.locked())
        return inner(command, timeout)

    rig.link.request = request  # type: ignore[method-assign]
    assert apply(rig, flash_count=4, lockout_ms=700).ok
    assert held == [True, True]


def test_a_released_port_refuses_the_apply(tmp_path: Path) -> None:
    """Also while the core did not get the end of the link yet."""
    rig = ready_rig(tmp_path)
    rig.core.link_released = True
    assert rig.core.link_ready
    answer = apply(rig, flash_count=4)
    assert answer.text == RELEASED_SETTINGS_TEXT and states(answer) == {"flash_count": "not_sent"}
    assert rig.link.commands == []


def test_the_answer_of_a_read_has_its_number(tmp_path: Path) -> None:
    """Finding 8: a save knows the answer to its own ``ReadSettings``."""
    rig = ready_rig(tmp_path)
    rig.core.handle(cmd.ChangeSetting("lockout_ms", 700))
    rig.core.handle(cmd.ReadSettings(7))
    rig.run_jobs()
    assert [e.request for e in rig.of(out.ControllerSettings)] == [0, 7]


# ----- a warning of the controller with an accepted value (issue #625) ---------------------------


#: Values of firmware 0.15.0 that are good together (the tests do not depend on its defaults).
GOOD = {"club_auto": 2, "mic_wait_ms": 200, "impact_margin_us": 5000, "impact_offset_mm": 50}


def new_rig(tmp_path: Path, **settings: Any) -> Rig:
    rig = Rig(tmp_path)
    rig.link.settings = {**cfg.default_settings(11), **GOOD, **settings}
    rig.ready(proto=11)
    inner = rig.link.request

    def request(command: str, timeout: float | None = None) -> Any:
        """The answer has the warning of the firmware (settings.c ``cmd_set``)."""
        answer = inner(command, timeout)
        words = command.split()
        warning = cfg.club_wait_warning(rig.link.settings)
        if words[0] != "set" or words[1] not in cfg.CLUB_WARN_NAMES or not warning:
            return answer
        text = f"{words[1]} {words[2]}\nThe value applies from the next arm.\n{warning}"
        return reply("set", text=text) if answer.ok else answer

    rig.link.request = request  # type: ignore[method-assign]
    return rig


def test_a_warning_of_the_controller_is_shown(tmp_path: Path) -> None:
    """An old profile: ``mic_wait_ms`` 50 and no ``club_auto``."""
    rig = new_rig(tmp_path)
    answer = apply(rig, mic_wait_ms=50, lockout_ms=700)
    assert answer.ok  # the controller has the values
    (text,) = rig.messages("warning")
    assert text.endswith(cfg.CLUB_CURVE_WAIT) and text.count("Warning:") == 1
    # The message comes after the answer: it stays in the large line of the window.
    events = [e for e in rig.events if isinstance(e, out.Message | out.SettingsApplied)]
    assert isinstance(events[-1], out.Message) and events[-1].text == text


@pytest.mark.parametrize(
    ("before", "values"),
    [
        ({}, {"mic_wait_ms": 250, "impact_offset_mm": 150}),
        ({}, {"mic_wait_ms": 50, "club_auto": 0}),  # a later 'set' of the job solves it
        ({}, {"impact_offset_mm": 200, "mic_wait_ms": 250}),
        # The 'set' that solves it gives no warning and does not tell that it is solved.
        (
            {"club_auto": 0, "ball_predict_us": 0, "mic_wait_ms": 50, "club_flash_count": 0},
            {"club_flash_count": 4, "club_delay_us": 5000, "club_flash_period_us": 2000},
        ),
    ],
)
def test_a_good_end_state_gives_no_warning(
    tmp_path: Path, before: dict[str, Any], values: dict[str, Any]
) -> None:
    rig = new_rig(tmp_path, **before)
    assert apply(rig, **values).ok
    assert rig.messages("warning") == []


def test_a_good_profile_gives_no_warning(tmp_path: Path) -> None:
    rig = new_rig(tmp_path, club_auto=0, mic_wait_ms=50, impact_margin_us=0, radar_min_hz=1500)
    values = {**cfg.default_settings(11), **GOOD}
    assert apply(rig, **values).ok and rig.link.settings == values
    assert rig.messages("warning") == []


def test_a_warning_stays_when_another_value_goes_after_it(tmp_path: Path) -> None:
    rig = new_rig(tmp_path)
    assert apply(rig, mic_wait_ms=50, club_flash_period_us=4000, flash_count=4).ok
    assert len(rig.messages("warning")) == 1
