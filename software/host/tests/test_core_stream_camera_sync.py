"""``camera_sync`` of a session with the cameras in stream mode (issue #527): the app sets ``delay``
in IDLE at the session start and before each arm, refuses another value, and sets the value from
before back at the session end. A session in trigger mode does not change it."""

from __future__ import annotations

from pathlib import Path

import pytest
from core_rig import BOOT, Rig, make_hello, relation, reply

from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.link.client import ControllerRestart, LinkReady, RequestTimeout

SYNC, SYNC_BACK = "set camera_sync delay", "set camera_sync strobe"
STREAM = {"a": "stream", "b": "stream"}


def make(tmp_path: Path, stream: bool = True, proto: int = 9) -> Rig:
    rig = Rig(tmp_path, modes=dict(STREAM)) if stream else Rig(tmp_path)  # type: ignore[arg-type]
    rig.ready(proto=proto)
    tick(rig, 1.1)
    return rig


def tick(rig: Rig, t_s: float) -> None:
    rig.at(t_s)
    rig.run_jobs()


def sync(rig: Rig) -> list[str]:
    return [c for c in rig.link.commands if "camera_sync" in c]


def test_the_session_start_sets_delay_without_the_tee_watcher(tmp_path: Path) -> None:
    rig = make(tmp_path)
    assert sync(rig) == [SYNC]
    assert rig.core.controller_settings["camera_sync"] == "delay"  # type: ignore[index]
    assert rig.core.session_settings["camera_sync"] == "strobe"  # type: ignore[index]
    (text,) = [m for m in rig.messages("info") if m.startswith("camera_sync strobe -> delay.")]
    assert "stream mode" in text
    changes = [e for e in rig.jsonl() if e.get("name") == "camera_sync"]
    assert [(e["old"], e["new"]) for e in changes] == [("strobe", "delay")]
    rig.core.handle(cmd.Ready())
    rig.run_jobs()
    assert sync(rig) == [SYNC] and rig.link.commands[-1].startswith("ready ")


def test_trigger_mode_keeps_the_value(tmp_path: Path) -> None:
    rig = make(tmp_path, stream=False)
    rig.core.handle(cmd.ChangeSetting("camera_sync", "delay"))
    rig.run_jobs()
    rig.core.handle(cmd.ChangeSetting("camera_sync", "strobe"))
    rig.run_jobs()
    rig.core.handle(cmd.EndSession())
    assert sync(rig) == [SYNC, SYNC_BACK]  # only those of the user
    assert rig.of(out.ControllerSettings)[-1].app_settings == {}


@pytest.mark.parametrize("answer", ["refused", "lost"])
def test_no_arm_without_delay(tmp_path: Path, answer: str) -> None:
    rig = Rig(tmp_path, modes=dict(STREAM))  # type: ignore[arg-type]
    no = reply("set", ok=False, text="Refused: no.")
    rig.link.replies[SYNC] = no if answer == "refused" else RequestTimeout("no ack")
    rig.ready(proto=9)
    tick(rig, 1.1)
    rig.core.handle(cmd.Ready())
    rig.run_jobs()
    assert not [c for c in rig.link.commands if c.startswith("ready")]
    assert any("The app did not arm." in m and "camera_sync" in m for m in rig.messages())
    # The app tries again in IDLE, and the next Ready arms.
    del rig.link.replies[SYNC]
    tick(rig, 8.0)
    assert rig.link.settings["camera_sync"] == "delay"
    rig.core.handle(cmd.Ready())
    rig.run_jobs()
    assert rig.link.commands[-1].startswith("ready ")


def test_after_a_restart_the_value_goes_again(tmp_path: Path) -> None:
    rig = make(tmp_path)
    rig.link.settings["camera_sync"] = "strobe"  # the default of the firmware
    now = rig.clock.now_ns()
    hello = make_hello(BOOT + 1, "0.13.0", 9)
    rig.core.handle(ControllerRestart(now, BOOT, BOOT + 1, hello, 1))
    rig.core.handle(LinkReady(now, hello, relation(BOOT + 1, 0, now)))
    rig.run_jobs()
    tick(rig, 1.3)
    assert rig.link.settings["camera_sync"] == "delay"
    assert SYNC_BACK not in rig.link.commands  # the restore of the session values keeps out of it


def test_the_session_end_sets_the_old_value_back(tmp_path: Path) -> None:
    rig = make(tmp_path)
    rig.core.handle(cmd.EndSession())
    assert rig.link.settings["camera_sync"] == "strobe"
    assert rig.link.commands[-3:] == ["stop", SYNC_BACK, "stop"]


def test_a_controller_that_has_delay_gets_no_command(tmp_path: Path) -> None:
    rig = Rig(tmp_path, modes=dict(STREAM))  # type: ignore[arg-type]
    rig.link.settings["camera_sync"] = "delay"
    rig.ready(proto=9)
    tick(rig, 1.1)
    rig.core.handle(cmd.EndSession())
    assert sync(rig) == []


def test_the_user_cannot_set_strobe(tmp_path: Path) -> None:
    rig = make(tmp_path)
    rig.core.handle(cmd.ChangeSetting("camera_sync", "strobe"))
    rig.run_jobs()
    (text,) = rig.messages("error")
    assert text.startswith("setting camera_sync not changed.") and "gives no flash" in text
    rig.core.handle(cmd.ReadSettings())
    rig.run_jobs()
    assert "camera_sync" in rig.of(out.ControllerSettings)[-1].app_settings

    # A profile: the other values go, and the result tells about this one.
    rig.core.handle(cmd.ApplySettings({"camera_sync": "strobe", "flash_count": 4}))
    rig.run_jobs()
    done = rig.of(out.SettingsApplied)[-1]
    assert {o.name: o.state for o in done.outcomes} == {
        "camera_sync": "not_sent",
        "flash_count": "set",
    }
    assert not done.ok and "stream mode" in done.outcomes[0].text
    assert sync(rig) == [SYNC] and rig.link.settings["flash_count"] == 4


# --- the review of pull request 529 ------------------------------------------------------------


def test_a_lost_link_at_the_session_end_gives_a_warning(tmp_path: Path) -> None:
    rig = make(tmp_path)
    rig.core.link_ready = False
    rig.core.handle(cmd.EndSession())
    assert rig.link.settings["camera_sync"] == "delay"
    (text,) = [m for m in rig.messages("warning") if "camera_sync 'delay'" in m]
    assert "need 'strobe'" in text and "the controller is not connected" in text


def test_no_warning_at_the_end_when_the_app_never_sent_delay(tmp_path: Path) -> None:
    rig = Rig(tmp_path, modes=dict(STREAM))  # type: ignore[arg-type]
    rig.core.handle(cmd.EndSession())  # no controller in this session
    assert not [m for m in rig.messages() if "camera_sync" in m]


@pytest.mark.parametrize("read", [False, True])
def test_a_lost_first_get_does_not_make_delay_the_value_from_before(
    tmp_path: Path, read: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = Rig(tmp_path, modes=dict(STREAM))  # type: ignore[arg-type]
    request, gets = rig.link.request, []

    def lost_once(command: str, timeout: float | None = None) -> object:
        if command == "get":
            gets.append(command)
            if len(gets) == 1:
                raise RequestTimeout("no ack")
        return request(command, timeout)

    monkeypatch.setattr(rig.link, "request", lost_once)
    rig.ready(proto=9)
    tick(rig, 1.1)
    assert rig.link.settings["camera_sync"] == "delay"
    if read:
        rig.core.handle(cmd.ReadSettings())
        rig.run_jobs()
    assert rig.core.session_settings["camera_sync"] == "strobe"  # type: ignore[index]
    rig.core.handle(cmd.EndSession())
    assert rig.link.settings["camera_sync"] == "strobe"
    assert rig.link.commands[-1] == "stop"


@pytest.mark.parametrize("read", [False, True])
def test_an_unknown_value_from_before_gives_a_warning(tmp_path: Path, read: bool) -> None:
    """``get`` is refused: ``delay`` goes all the same, and the end tells that it stays. A later
    ``get`` with ``delay`` does not give the value from before."""
    rig = Rig(tmp_path, modes=dict(STREAM))  # type: ignore[arg-type]
    rig.link.replies["get"] = reply("get", ok=False, text="Refused: no.")
    rig.ready(proto=9)
    tick(rig, 1.1)
    assert sync(rig) == [SYNC]
    if read:
        del rig.link.replies["get"]
        rig.core.handle(cmd.ReadSettings())
        rig.run_jobs()
    rig.core.handle(cmd.EndSession())
    (text,) = [m for m in rig.messages("warning") if "camera_sync 'delay'" in m]
    assert "does not know the value from before" in text


@pytest.mark.parametrize("proto", [2, 9])
def test_a_trigger_session_corrects_a_delay_that_a_crash_left(tmp_path: Path, proto: int) -> None:
    rig = Rig(tmp_path)
    rig.link.settings["camera_sync"] = "delay"
    rig.ready(proto=proto)
    tick(rig, 1.1)
    assert sync(rig) == [SYNC_BACK] and rig.link.settings["camera_sync"] == "strobe"
    (text,) = [m for m in rig.messages("warning") if "camera_sync 'delay'" in m]
    assert "The app sets camera_sync to 'strobe'." in text
    assert rig.core.session_settings["camera_sync"] == "strobe"  # type: ignore[index]
    # Only at the session start: the value of the user applies after that.
    rig.core.handle(cmd.ChangeSetting("camera_sync", "delay"))
    rig.run_jobs()
    tick(rig, 9.0)
    rig.core.handle(cmd.EndSession())
    assert sync(rig) == [SYNC_BACK, SYNC] and rig.link.settings["camera_sync"] == "delay"


def test_without_cameras_delay_stays(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A test of the strobe without cameras needs ``delay`` (hardware-interface.md)."""
    rig = Rig(tmp_path)
    monkeypatch.setattr(rig.frames, "mode", lambda camera: None)
    rig.link.settings["camera_sync"] = "delay"
    rig.ready(proto=9)
    tick(rig, 1.1)
    assert sync(rig) == [] and not [m for m in rig.messages() if "camera_sync" in m]


def test_old_firmware_with_stream_cameras_does_not_arm(tmp_path: Path) -> None:
    rig = make(tmp_path, proto=2)
    rig.core.handle(cmd.ReadSettings())
    rig.run_jobs()
    assert rig.of(out.ControllerSettings)[-1].app_settings == {}
    rig.core.handle(cmd.Ready())
    rig.core.handle(cmd.BenchArm(seconds=60, confirmed=True))
    rig.run_jobs()
    assert not [c for c in rig.link.commands if c.startswith("ready")] and sync(rig) == []
    state = rig.of(out.ArmState)[-1]
    assert not state.can_arm and "gives no flash. Load newer firmware." in state.reason
    rig.core.handle(cmd.ChangeSetting("camera_sync", "delay"))
    rig.run_jobs()
    assert sync(rig) == [] and "firmware 0.5.0 or later" in rig.messages("error")[-1]


def test_old_firmware_with_trigger_cameras_arms(tmp_path: Path) -> None:
    rig = make(tmp_path, stream=False, proto=2)
    rig.core.handle(cmd.Ready())
    rig.run_jobs()
    assert rig.link.commands[-1].startswith("ready ")


def test_delay_of_the_user_does_not_replace_the_value_from_before(tmp_path: Path) -> None:
    rig = Rig(tmp_path, modes=dict(STREAM))  # type: ignore[arg-type]
    rig.ready(proto=9)  # before the app sets its value
    rig.core.handle(cmd.ChangeSetting("camera_sync", "delay"))
    rig.core.handle(cmd.ApplySettings({"camera_sync": "delay"}))
    rig.run_jobs()
    assert rig.messages("error")[0].startswith("setting camera_sync not changed.")
    tick(rig, 1.1)
    assert rig.core.session_settings["camera_sync"] == "strobe"  # type: ignore[index]
    rig.core.handle(cmd.EndSession())
    assert rig.link.settings["camera_sync"] == "strobe"
