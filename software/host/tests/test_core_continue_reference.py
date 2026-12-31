"""A session that the app continues after a crash (issue #428) with the mode and the reference
data of issue #140 (design 10.3): the file wins, the output obeys the mode, and the count and
the changes include the records of the earlier part.

The tests use the real ``CaptureApp``, the simulated controller and a simulated OpenGolfSim on a
free port. The values are made for the tests. They are not from a device.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from integration_rig import (
    Events,
    SimSetup,
    crash,
    running_session_info,
    session_folder,
    shoot,
    start_app,
)
from ogs_server import SimOpenGolfSim
from test_runner import NoKeys

from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.app import CaptureApp, SessionParams
from flopshot.core.referencing import OUTPUT_OFF_TEXT
from flopshot.link.transport import TcpTransport
from flopshot.output.integration import OpenGolfSimConfig
from flopshot.runner import cli
from flopshot.storage import reference as ref
from flopshot.storage.reference import MEASURED, Device, ReferenceSettings, ReferenceValue

#: ``settings`` of the earlier part, with content that this version does not know.
STORED: dict[str, Any] = {
    "arm_time_s": 60,
    "later_setting": 7,
    "reference": {
        "device": {"model": "MLM2PRO", "serial": "of the file"},
        "ball": "rpt",
        "units": {"speed": "knots", "distance": "m"},
        "fields": ["ball_speed", "later_field"],
        "auto_open": True,
        "later": {"x": 1},
    },
}
#: The values of another place (the start-session window, a default): the file wins.
OTHER = ReferenceSettings(device=Device("other device"), ball="normal")


@pytest.fixture
def ogs() -> Iterator[SimOpenGolfSim]:
    with SimOpenGolfSim() as server:
        yield server


def speed(value: float) -> dict[str, ReferenceValue]:
    return {"ball_speed": ReferenceValue(value, "mph", MEASURED)}


def ball_speed(folder: Path, number: int) -> Any:
    record = folder / "records" / f"{number:04d}_shot"
    value = ref.read_reference(record).reference.state.values.get("ball_speed")
    return None if value is None else value.value


def saved(events: Events, request: int) -> out.ReferenceChanged:
    (event,) = events.wait(
        out.ReferenceChanged, pred=lambda e: e.request == request and not e.queued
    )
    assert event.ok, event.text
    return event


def crashed(tmp_path: Path, sim: SimSetup, records: int = 2) -> Path:
    """A session of the real app with records and reference data, then a crash."""
    app, events = start_app(tmp_path, sim)
    sim.server.controller.test_ready()
    shoot(app, events, list(range(1, records + 1)))
    app.command(cmd.EnterReference(speed(101.0), 1, 1))
    app.command(cmd.EnterReference(speed(102.0), 2, 2))
    for request in (1, 2):
        saved(events, request)
    crash(app)
    return session_folder(tmp_path)


def session_json(folder: Path) -> dict[str, Any]:
    return json.loads((folder / "session.json").read_text(encoding="utf-8"))


def set_settings(folder: Path, mode: Any) -> dict[str, Any]:
    """Write ``STORED`` and the mode (None: no field) into session.json."""
    data = session_json(folder)
    data["settings"] = {**STORED, **({} if mode is None else {"mode": mode})}
    (folder / "session.json").write_text(json.dumps(data), encoding="utf-8")
    return data["settings"]


def continue_app(
    folder: Path, sim: SimSetup, ogs: SimOpenGolfSim, **params: Any
) -> tuple[CaptureApp, Events]:
    """The path of the app, with the option ``--opengolfsim`` and other values in the
    parameters."""
    events = Events()
    app = CaptureApp(
        SessionParams(
            "not used", None, continue_folder=folder, mode="opengolfsim", reference=OTHER, **params
        ),
        TcpTransport("127.0.0.1", sim.server.port),
        sim.cameras,
        listeners=[events],
        link_options={"reconnect_s": 0.2},
        opengolfsim=OpenGolfSimConfig(enabled=True, host=ogs.host, port=ogs.port, timeout_s=2.0),
    )
    app.start()
    events.wait(out.LinkStatus, pred=lambda e: e.ready)
    events.wait(out.ArmState, pred=lambda e: e.state != "stopped" and not e.unconfirmed)
    events.wait(out.CameraStatus, 2, pred=lambda e: e.connected)
    return app, events


def texts(events: Events, level: str = "warning") -> list[str]:
    return [e.text for e in events.of(out.Message, lambda e: e.level == level)]


# ---------------------------------------------------------------- the mode and the output


@pytest.mark.parametrize("mode", ["capture", None, "range"])
def test_the_file_wins_and_the_output_stays_off_in_capture_mode(
    tmp_path: Path, sim_setup: SimSetup, ogs: SimOpenGolfSim, mode: str | None
) -> None:
    """Points 1, 2 and 4: no mode in the file, or a mode that is not known, is capture mode."""
    folder = crashed(tmp_path, sim_setup)
    before = set_settings(folder, mode)
    app, events = continue_app(folder, sim_setup, ogs)
    assert app.core is not None and app.writer is not None
    assert {e.mode for e in events.of(out.ModeChanged)} == {"capture"} == {app.params.mode}
    assert ("'range' is not known" in " ".join(texts(events))) is (mode == "range")
    settings = events.of(out.ReferenceSettingsChanged)[0].settings
    assert settings == app.params.reference != OTHER
    assert settings.device.serial == "of the file" and settings.ball == "rpt"
    assert settings.extra == {"later": {"x": 1}}
    assert settings.ignored == {
        "units": {"speed": "knots"},
        "fields": ("ball_speed", "later_field"),
    }
    # The output: off, with the reason; also after a Connect. Nothing connects.
    assert OUTPUT_OFF_TEXT in texts(events) and "menu Session, Mode" in OUTPUT_OFF_TEXT
    config = OpenGolfSimConfig(enabled=True, host=ogs.host, port=ogs.port)
    app.command(cmd.SetOpenGolfSim(config))
    sim_setup.server.controller.test_ready()
    shoot(app, events, [3])
    settings_now = running_session_info(app).extra["settings"]
    assert settings_now == before  # the continue wrote no mode, no settings
    assert texts(events).count(OUTPUT_OFF_TEXT) == 2
    assert not app.core.opengolfsim or not app.core.opengolfsim.config.enabled
    app.end()
    assert ogs.connections == 0 and ogs.messages == []
    assert session_json(folder)["settings"] == before


def test_opengolfsim_mode_in_the_file_has_the_rules_of_a_new_session(
    tmp_path: Path, sim_setup: SimSetup, ogs: SimOpenGolfSim
) -> None:
    folder = crashed(tmp_path, sim_setup)
    before = set_settings(folder, "opengolfsim")
    app, events = continue_app(folder, sim_setup, ogs)  # with the option: on from the start
    assert app.params.mode == "opengolfsim"
    events.wait(out.OpenGolfSimStatus, pred=lambda e: e.link == "connected")
    app.end()
    assert ogs.connections == 1 and OUTPUT_OFF_TEXT not in texts(events)
    assert session_json(folder)["settings"] == before


def test_opengolfsim_mode_in_the_file_does_not_start_the_output_itself(
    tmp_path: Path, sim_setup: SimSetup, ogs: SimOpenGolfSim
) -> None:
    folder = crashed(tmp_path, sim_setup)
    set_settings(folder, "opengolfsim")
    params = SessionParams("x", None, continue_folder=folder)
    app, events = start_app(tmp_path, sim_setup, params=params)
    assert events.of(out.ModeChanged)[-1].mode == "opengolfsim"
    assert app.core is not None and app.core.opengolfsim is None
    # Connect: an action of the user in this run.
    config = OpenGolfSimConfig(enabled=True, host=ogs.host, port=ogs.port, timeout_s=2.0)
    app.command(cmd.SetOpenGolfSim(config))
    events.wait(out.OpenGolfSimStatus, pred=lambda e: e.link == "connected")
    app.end()


def test_the_runner_continues_in_the_mode_of_the_file(
    tmp_path: Path, ogs: SimOpenGolfSim, sim_setup: SimSetup, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = crashed(tmp_path, sim_setup)
    args = ["--sim", "--seconds", "0.3", "--continue", str(folder), "--opengolfsim"]
    args += ["--opengolfsim-port", str(ogs.port)]
    assert cli.main(args, keys=NoKeys()) == 0
    assert OUTPUT_OFF_TEXT in capsys.readouterr().out
    assert ogs.connections == 0 and session_json(folder)["settings"]["mode"] == "capture"


# ---------------------------------------------------------------- the records and the count


def test_the_records_before_the_crash_keep_their_reference_data(
    tmp_path: Path, sim_setup: SimSetup
) -> None:
    """Point 3: the count includes them, a new record gets its data, and a change of an earlier
    record starts from its file."""
    folder = crashed(tmp_path, sim_setup, records=3)
    files = [folder / "records" / f"{n:04d}_shot" / "reference.json" for n in (1, 2)]
    before = [f.read_bytes() for f in files]
    params = SessionParams("x", None, continue_folder=folder)
    app, events = start_app(tmp_path, sim_setup, params=params)
    events.wait(out.ReferenceCount, pred=lambda e: (e.with_data, e.records) == (2, 3))
    (loaded,) = events.of(out.ReferenceLoaded)
    assert loaded.number == 3 and loaded.reference == ref.EMPTY
    sim_setup.server.controller.test_ready()
    shoot(app, events, [4])
    app.command(cmd.EnterReference(speed(104.0), 11))
    assert saved(events, 11).number == 4
    events.wait(out.ReferenceCount, pred=lambda e: (e.with_data, e.records) == (3, 4))
    assert [f.read_bytes() for f in files] == before
    # The core did not read record 2 at the start: the writer reads its file first.
    app.command(cmd.EnterReference(speed(99.0), 12, 2))
    reference = saved(events, 12).reference
    assert reference is not None and len(reference.history) == 2
    app.command(cmd.UndoReference(13, 2))
    saved(events, 13)
    app.end()
    assert [ball_speed(folder, n) for n in (1, 2, 3, 4)] == [101.0, 102.0, None, 104.0]


def test_the_last_record_before_the_crash_is_the_last_record_after_the_continue(
    tmp_path: Path, sim_setup: SimSetup
) -> None:
    """Before the first new shot, the panel changes the last record of the earlier part, as the
    report keys do. It gets the stored values first."""
    folder = crashed(tmp_path, sim_setup)
    params = SessionParams("x", None, continue_folder=folder)
    app, events = start_app(tmp_path, sim_setup, params=params)
    (loaded,) = events.of(out.ReferenceLoaded)
    assert loaded.number == 2 and loaded.reference is not None
    assert loaded.reference.state.values == speed(102.0)
    # A change of an earlier run has no undo here.
    app.command(cmd.UndoReference(1, 2))
    events.wait(out.ReferenceChanged, pred=lambda e: e.request == 1 and not e.ok)
    app.command(cmd.EnterReference(None, 2))
    assert saved(events, 2).number == 2
    app.end()
    reference = ref.read_reference(folder / "records" / "0002_shot").reference
    assert reference.state.reading == ref.NO_READING and len(reference.history) == 2


def test_a_damaged_file_of_the_last_record_is_not_replaced(
    tmp_path: Path, sim_setup: SimSetup
) -> None:
    folder = crashed(tmp_path, sim_setup)
    path = folder / "records" / "0002_shot" / "reference.json"
    path.write_text("{", encoding="utf-8")
    params = SessionParams("x", None, continue_folder=folder)
    app, events = start_app(tmp_path, sim_setup, params=params)
    assert events.of(out.ReferenceLoaded)[0].reference is None
    events.wait(out.Message, pred=lambda e: e.level == "warning" and "record 2" in e.text)
    app.command(cmd.EnterReference(speed(1.0), 1))
    events.wait(out.ReferenceChanged, pred=lambda e: e.request == 1 and not e.ok)
    app.end()
    assert path.read_text(encoding="utf-8") == "{"
