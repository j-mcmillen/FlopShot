"""The core gives the controller port free for the firmware update and takes it back
(``ReleaseController``, ``ControllerReleased``; capture app design 10.2, issue #195).

The first tests drive the core without threads (core_rig). The last test runs the real
``CaptureApp`` with the simulated controller and a transport that fails the test if the core
opens the port or writes to it while the update has it; the update itself is the real
``update_firmware`` with the fake flasher of part 1 (no esptool, no hardware).
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import core_rig
import pytest
from core_rig import Rig
from firmware_fakes import SimFlasher
from firmware_images import ImageSpec, merged_image
from integration_rig import Events
from test_core_safety import is_arm_command
from test_link_release import GuardTransport

from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.app import CaptureApp, SessionParams
from flopshot.core.core import (
    RELEASE_ARMED_TEXT,
    RELEASE_RECORD_TEXT,
    RELEASED_SETTINGS_TEXT,
    RELEASED_TEXT,
    TAKE_BACK_TEXT,
)
from flopshot.firmware import Outcome, UpdateTiming, update_firmware
from flopshot.firmware.image import inspect_bytes
from flopshot.link.client import LinkConnected, LinkDisconnected, LinkReleased
from flopshot.link.transport import TcpTransport
from flopshot.sim import SimServer


class ReleasableLink(core_rig.FakeLink):
    """The fake link of the rig with the three port methods of the link client."""

    def __init__(self) -> None:
        super().__init__()
        self.calls: list[str] = []

    def release_port(self) -> None:
        self.calls.append("release")

    def resume_port(self) -> None:
        self.calls.append("resume")

    def reconnect_now(self) -> None:
        self.calls.append("reconnect")


@pytest.fixture
def rig(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Rig:
    monkeypatch.setattr(core_rig, "FakeLink", ReleasableLink)
    r = Rig(tmp_path)
    r.core.handle(LinkConnected(r.clock.now_ns(), "COM_TEST_FW"))
    r.ready()
    r.feed(['{"t":"state","state":"idle"}'])  # the stop of the session start is confirmed
    r.run_jobs()
    return r


def _release(r: Rig) -> None:
    r.core.handle(cmd.ReleaseController(True))
    r.core.handle(LinkDisconnected(r.clock.now_ns(), "COM_TEST_FW", "released"))
    r.core.handle(LinkReleased(r.clock.now_ns(), "COM_TEST_FW"))
    r.run_jobs()


def _answers(r: Rig) -> list[out.ControllerReleased]:
    return r.of(out.ControllerReleased)


def test_the_core_releases_the_port_and_answers_when_it_is_closed(rig: Rig) -> None:
    link: Any = rig.link
    rig.core.handle(cmd.ReleaseController(True))
    assert link.calls == ["release"] and rig.core.link_released
    assert _answers(rig) == []  # the answer comes when the link client closed the port
    rig.core.handle(LinkDisconnected(rig.clock.now_ns(), "COM_TEST_FW", "released"))
    rig.core.handle(LinkReleased(rig.clock.now_ns(), "COM_TEST_FW"))
    (answer,) = _answers(rig)
    assert answer.released and answer.ok and answer.port == "COM_TEST_FW"
    status = rig.of(out.LinkStatus)[-1]
    assert status.released and not status.connected and status.port == "COM_TEST_FW"
    assert status.text == RELEASED_TEXT
    # No "the app tries to connect again" warning for a port that the app released itself.
    assert not [m for m in rig.messages("warning") if "connect again" in m]


def test_the_core_does_not_arm_while_the_port_is_released(rig: Rig) -> None:
    _release(rig)
    sent = len(rig.link.commands)
    arm = rig.of(out.ArmState)[-1]
    assert not arm.can_arm and "firmware update" in arm.reason
    rig.core.handle(cmd.Ready())
    rig.core.handle(cmd.BenchArm(30, True))
    rig.run_jobs()
    assert rig.link.commands[sent:] == []
    assert not [c for c in rig.link.commands if is_arm_command(c)]


def test_a_reconnect_request_does_not_open_a_released_port(rig: Rig) -> None:
    link: Any = rig.link
    _release(rig)
    rig.core.handle(cmd.Reconnect("controller"))
    assert link.calls == ["release"]
    assert any("released for the firmware update" in m for m in rig.messages("info"))


def test_the_core_refuses_the_release_while_the_strobe_is_armed(rig: Rig) -> None:
    link: Any = rig.link
    rig.state_ready()
    rig.core.handle(cmd.ReleaseController(True))
    (answer,) = _answers(rig)
    assert not answer.ok and not answer.released and answer.text == RELEASE_ARMED_TEXT
    assert link.calls == [] and not rig.core.link_released


def test_the_core_refuses_the_release_while_a_shot_record_is_open(rig: Rig) -> None:
    link: Any = rig.link
    rig.feed(rig.lines(1, 5.0)[:1])  # the first line of a shot: the record is open
    assert rig.core.record_in_progress()
    rig.core.handle(cmd.ReleaseController(True))
    (answer,) = _answers(rig)
    assert not answer.ok and answer.text == RELEASE_RECORD_TEXT
    assert link.calls == []


def test_a_second_release_is_refused_and_does_not_call_the_link_again(rig: Rig) -> None:
    link: Any = rig.link
    _release(rig)
    rig.core.handle(cmd.ReleaseController(True))
    assert not _answers(rig)[-1].ok and link.calls == ["release"]


def test_the_take_back_resumes_the_port_and_connects_as_the_menu_does(rig: Rig) -> None:
    link: Any = rig.link
    _release(rig)
    rig.core.handle(cmd.ReleaseController(False))
    assert link.calls == ["release", "resume", "reconnect"]
    answer = _answers(rig)[-1]
    assert not answer.released and answer.ok
    assert not rig.core.link_released
    assert rig.of(out.ArmState)[-1].reason == "The controller is not connected."
    # A late LinkReleased after the take-back changes nothing.
    rig.core.handle(LinkReleased(rig.clock.now_ns(), "COM_TEST_FW"))
    assert len(_answers(rig)) == 2


def test_the_take_back_ends_the_released_status_also_without_a_controller(rig: Rig) -> None:
    """The status leaves RELEASED at the take-back, not only when the port opens again (a
    controller that does not come back must not show RELEASED for ever)."""
    _release(rig)
    assert rig.of(out.LinkStatus)[-1].released
    rig.core.handle(cmd.ReleaseController(False))
    status = rig.of(out.LinkStatus)[-1]
    assert not status.released and not status.connected and not status.ready
    assert status.text == TAKE_BACK_TEXT and status.port == "COM_TEST_FW"
    # No LinkConnected comes (the controller does not come back): the status stays so.
    rig.run_jobs()
    assert not rig.of(out.LinkStatus)[-1].released


def test_settings_commands_are_refused_while_the_port_is_released(rig: Rig) -> None:
    """Nothing goes to the controller, and the text does not tell of a 'set' without an answer."""
    _release(rig)
    sent = len(rig.link.commands)
    rig.core.handle(cmd.ChangeSetting("flash_count", 4))
    rig.core.handle(cmd.ReadSettings())
    rig.run_jobs()
    assert rig.link.commands[sent:] == []
    warnings = rig.messages("warning")
    assert warnings.count(RELEASED_SETTINGS_TEXT) == 2
    assert not [m for m in rig.messages() if "no answer to 'set'" in m]
    # After the take-back the settings commands go again.
    rig.core.handle(cmd.ReleaseController(False))
    rig.core.handle(cmd.ReadSettings())
    rig.run_jobs()
    assert "get" in [c.split()[0] for c in rig.link.commands[sent:]]


def test_the_link_status_carries_the_port_name(rig: Rig) -> None:
    statuses = rig.of(out.LinkStatus)
    assert statuses[0].port == "COM_TEST_FW" and statuses[-1].ready
    assert statuses[-1].port == "COM_TEST_FW"


# ------------------------------------------------------------------ with the threads


FAST = UpdateTiming(
    hello_s=3.0,
    hello_try_s=0.3,
    request_s=1.0,
    console_s=0.3,
    release_s=0.2,
    reconnect_s=5.0,
    reopen_s=0.1,
)


def test_the_core_does_not_touch_the_port_while_the_update_has_it(tmp_path: Path) -> None:
    """The real CaptureApp and link client (reconnect each 0.05 s), the simulated controller,
    the real update sequence with the fake flasher. The guard transport of the core fails the
    test if the core opens the port or writes to it between the release and the take-back."""
    server = SimServer(port=0, seed=5)
    server.start()
    guard = GuardTransport(server.port)
    events = Events()
    app = CaptureApp(
        SessionParams("fw", tmp_path),
        guard,
        {},
        listeners=[events],
        link_options={"reconnect_s": 0.05},
    )
    image = inspect_bytes(merged_image(ImageSpec(version="0.7.0")), "fw.bin")
    try:
        app.start()
        events.wait(out.LinkStatus, pred=lambda e: e.ready)
        events.wait(out.ArmState, pred=lambda e: e.state == "idle" and not e.unconfirmed)
        app.command(cmd.ReleaseController(True))
        (answer,) = events.wait(out.ControllerReleased)
        assert answer.ok and answer.released and answer.port == "COM_TEST_FW"
        assert not guard.is_open
        guard.forbidden.set()  # from here the port belongs to the update
        # The user pushes R and "Connect the controller again": nothing reaches the port.
        app.command(cmd.Ready())
        app.command(cmd.Reconnect("controller"))
        flasher = SimFlasher(server)
        result = update_firmware(
            "COM_TEST_FW",
            image,
            flasher=flasher,
            transport_factory=lambda: TcpTransport("127.0.0.1", server.port),
            timing=FAST,
        )
        assert result.outcome is Outcome.UPDATED, result.text
        assert flasher.port_free_at_write is True
        time.sleep(0.3)  # six reconnect intervals of the core after the update
        assert guard.violations == []
        guard.forbidden.clear()
        opens = guard.opens
        app.command(cmd.ReleaseController(False))
        ready = events.wait(
            out.LinkStatus, pred=lambda e: e.ready and (e.hello or {}).get("fw") == "0.7.0"
        )
        assert ready and guard.opens == opens + 1
        assert [a.released for a in events.of(out.ControllerReleased)] == [True, False]
        arms = events.of(out.ArmState)
        assert any("firmware update" in a.reason for a in arms)
    finally:
        app.end()
        server.close()
    assert guard.violations == []
    assert not [ln for ln in server.controller.lines_received if is_arm_command(ln)]


def _wait_for(done: Any, timeout: float = 10.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if done():
            return True
        time.sleep(0.02)
    return bool(done())


def test_the_session_settings_are_on_the_controller_again_after_the_update(
    tmp_path: Path,
) -> None:
    """The new firmware starts with its default settings. After the take-back the core finds
    the restart and sends the session settings again (design 7.2, step 4). The real CaptureApp
    and link client, the simulated controller and the real update sequence (fake flasher)."""
    server = SimServer(port=0, seed=5)
    server.start()
    guard = GuardTransport(server.port)
    events = Events()
    app = CaptureApp(
        SessionParams("fw", tmp_path),
        guard,
        {},
        listeners=[events],
        link_options={"reconnect_s": 0.05},
    )
    image = inspect_bytes(merged_image(ImageSpec(version="0.7.0")), "fw.bin")

    def sim_settings() -> tuple[object, object]:
        s = server.controller.settings  # a restart of the simulator makes a new dict
        return s["flash_count"], s["lockout_ms"]

    try:
        app.start()
        events.wait(out.LinkStatus, pred=lambda e: e.ready)
        events.wait(out.ArmState, pred=lambda e: e.state == "idle" and not e.unconfirmed)
        defaults = sim_settings()
        assert defaults != (5, 700)
        app.command(cmd.ChangeSetting("flash_count", 5))
        app.command(cmd.ChangeSetting("lockout_ms", 700))
        assert _wait_for(lambda: sim_settings() == (5, 700))
        app.command(cmd.ReleaseController(True))
        (answer,) = events.wait(out.ControllerReleased)
        assert answer.ok and answer.released
        guard.forbidden.set()
        result = update_firmware(
            "COM_TEST_FW",
            image,
            flasher=SimFlasher(server),
            transport_factory=lambda: TcpTransport("127.0.0.1", server.port),
            timing=FAST,
        )
        assert result.outcome is Outcome.UPDATED, result.text
        # The restart of the new firmware: the default settings.
        assert sim_settings() == defaults
        guard.forbidden.clear()
        app.command(cmd.ReleaseController(False))
        events.wait(out.LinkStatus, pred=lambda e: e.ready and (e.hello or {}).get("fw") == "0.7.0")
        assert _wait_for(lambda: sim_settings() == (5, 700))
        assert events.of(out.ControllerRestarted)
    finally:
        app.end()
        server.close()
    assert guard.violations == []
    assert not [ln for ln in server.controller.lines_received if is_arm_command(ln)]
