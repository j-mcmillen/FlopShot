"""The app continues a session that has no end (issue #428): ``SessionParams.continue_folder``."""

from __future__ import annotations

import dataclasses
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from integration_rig import SimSetup, crash, session_folder, shoot, start_app

from flopshot.analysis.calibration import MovementStatus
from flopshot.calibration.store import (
    get_active_calibration_result,
    save_camera_calibration,
    save_record_movement,
    save_session_calibration,
    update_session_calibration_info,
    update_session_calibration_state,
)
from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.app import CaptureApp, SessionParams
from flopshot.core.calibration import check_session_calibration
from flopshot.link.transport import TcpTransport
from flopshot.storage.lock import SessionLock
from flopshot.storage.model import AppInfo
from flopshot.storage.reader import read_labels, read_session, read_shot
from flopshot.storage.recovery import find_open_sessions
from flopshot.storage.session import Session
from flopshot.synth.arrangement import Arrangement, place
from flopshot.synth.calibration import (
    synthetic_camera_calibration,
    synthetic_session_calibration,
)
from flopshot.synth.camcal import exact_result

SC_ID = "sc-2026-12-20-1"


def continue_app(folder: Path, sim: SimSetup, **kw: Any) -> tuple[CaptureApp, Any]:
    params = SessionParams("not used", None, continue_folder=folder, **kw)
    return start_app(folder.parent, sim, params=params)


# ------------------------------------------------------------ end to end with the simulator


def test_continue_after_a_crash(tmp_path: Path, sim_setup: SimSetup) -> None:
    app, events = start_app(tmp_path, sim_setup)
    sim_setup.server.controller.test_ready()
    shoot(app, events, [1, 2])
    app.command(cmd.SetCurrent("club", "PW"))
    app.command(cmd.SetArmTime(120))
    shoot(app, events, [3])
    crash(app)
    folder = session_folder(tmp_path)
    before = read_session(folder)
    assert before.info.end_utc is None and len(before.records) == 3
    # The app stopped before the rename of record 3, and in the middle of record 4.
    (folder / "records" / "0003_shot").rename(folder / "records" / "0003_shot.partial")
    (folder / "records" / "0004_shot.partial").mkdir()
    # An older version of the app made the first part.
    data = json.loads((folder / "session.json").read_text(encoding="utf-8"))
    data["app"]["version"] = "0.0.1"
    (folder / "session.json").write_text(json.dumps(data), encoding="utf-8")

    app, events = continue_app(folder, sim_setup, player="Pete")
    assert app.session is not None and app.session.folder == folder
    assert app.params.name == "integration" and app.params.data_root == tmp_path
    (event,) = events.of(out.SessionContinued)
    assert event.count == 3 and [r.number for r in event.records] == [1, 2, 3]
    values = events.of(out.CurrentValues)[0]
    assert (values.club, values.ball, values.player) == ("PW", "normal", "Pete")
    counts = events.of(out.SessionCountsEvent)[0]
    assert counts.false_trigger_count == 0
    assert app.core is not None and app.core.arm.arm_time_s == 120
    # A report key changes the last record of the session, also before the first new shot.
    app.command(cmd.ToggleReport("bad_capture"))
    events.wait(out.LabelsChanged, pred=lambda e: e.number == 3)
    sim_setup.server.controller.test_ready()
    shoot(app, events, [5])
    info = app.end()
    assert app.end_errors == [] and info is not None and info.end_utc is not None
    assert (info.counts.shots, info.counts.passed, info.counts.bad_capture) == (4, 4, 1)

    data = read_session(folder)
    assert list(tmp_path.iterdir()) == [folder]  # no second session
    assert [r.number for r in data.records] == [1, 2, 3, 5]
    assert [r.path.name for r in data.partial] == ["0004_shot.partial"]
    assert data.info.session_id == before.info.session_id
    assert data.info.start_utc == before.info.start_utc and data.info.name == "integration"
    assert data.info.players == ["Jordan", "Pete"]
    assert data.info.app.version == "0.0.1"  # the version of the session start
    assert data.info.controller == before.info.controller
    old, new = read_shot(data.records[1].path), read_shot(data.records[-1].path)
    assert new.app.version == AppInfo.current().version != "0.0.1"
    assert (new.labels.club, new.labels.ball, new.labels.player) == ("PW", "normal", "Pete")
    assert new.controller.boot == old.controller.boot == 1  # the controller did not restart
    assert new.session_id == old.session_id
    types = [e["type"] for e in data.events]
    assert types.count("session_start") == 2 and types.count("session_end") == 1
    resume = next(e for e in data.events if e.get("resume"))
    after = data.events[data.events.index(resume) :]
    assert [e["record"] for e in after if e["type"] == "record"] == [3, 5]
    assert [e.get("recovered") for e in after if e["type"] == "record"] == [True, None]
    assert data.events[-1]["type"] == "session_end" and "recovered" not in data.events[-1]
    assert find_open_sessions(tmp_path) == []


def test_continue_after_a_restart_of_the_controller(tmp_path: Path, sim_setup: SimSetup) -> None:
    """``controller.boot`` and ``shot_id`` identify a shot: a restart while no app had the
    session open gives the next start-up number. Other settings give a warning."""
    sim_setup.server.controller.settings["flash_count"] = 4
    app, events = start_app(tmp_path, sim_setup)
    sim_setup.server.controller.test_ready()
    shoot(app, events, [1])
    crash(app)
    sim_setup.server.restart()  # its settings are the default settings again
    folder = session_folder(tmp_path)
    app, events = continue_app(folder, sim_setup)
    (warning,) = events.wait(out.Message, pred=lambda e: "earlier part of this session" in e.text)
    assert "flash_count 4 -> " in warning.text and "lockout_ms 100 -> " in warning.text
    sim_setup.server.controller.test_ready()
    shoot(app, events, [2])
    app.end()
    assert [read_shot(r.path).controller.boot for r in read_session(folder).records] == [1, 2]


def test_a_restart_in_a_continued_session_sends_the_present_values(
    tmp_path: Path, sim_setup: SimSetup
) -> None:
    """The settings of the earlier part (issue #428) are only compared: the app never sends
    them. After values were applied (a unit profile, issue #427), a restart of the controller
    gets the values that the session has then."""
    ctl = sim_setup.server.controller
    ctl.settings.update(flash_count=4, lockout_ms=700)
    app, events = start_app(tmp_path, sim_setup)
    ctl.test_ready()
    shoot(app, events, [1])
    crash(app)
    sim_setup.server.restart()  # the default settings: 8 flashes, 500 ms
    n = len(ctl.lines_received)
    app, events = continue_app(session_folder(tmp_path), sim_setup)
    (warning,) = events.wait(out.Message, pred=lambda e: "earlier part of this session" in e.text)
    assert "flash_count 4 -> 8" in warning.text and "lockout_ms 700 -> 500" in warning.text
    events.wait(out.ArmState, pred=lambda e: e.state == "idle" and not e.unconfirmed)

    def sets() -> list[str]:
        return [x[x.index("set ") :] for x in ctl.lines_received[n:] if "set " in x]

    assert sets() == [] and ctl.settings["flash_count"] == 8
    app.command(cmd.ApplySettings({"flash_count": 6, "mic_wait_ms": 60}))
    (answer,) = events.wait(out.SettingsApplied)
    assert answer.ok and sorted(sets()) == ["set flash_count 6", "set mic_wait_ms 60"]

    n = len(ctl.lines_received)
    sim_setup.server.restart()
    events.wait(out.Message, pred=lambda e: "mic_wait_ms: 200 -> 60 (session value)" in e.text)
    assert sorted(sets()) == ["set flash_count 6", "set mic_wait_ms 60"]
    assert (ctl.settings["flash_count"], ctl.settings["lockout_ms"]) == (6, 500)
    # The comparison with the earlier part is one time, at the start.
    assert len(events.of(out.Message, lambda e: "earlier part of this session" in e.text)) == 1
    app.end()


def test_continue_keeps_the_data_of_a_camera_that_does_not_connect(
    tmp_path: Path, sim_setup: SimSetup
) -> None:
    app, events = start_app(tmp_path, sim_setup)
    crash(app)
    folder = session_folder(tmp_path)
    before = read_session(folder).info
    assert before.cameras["a"] is not None and before.cameras["b"] is not None
    params = SessionParams("x", None, continue_folder=folder)
    app = CaptureApp(
        params,
        TcpTransport("127.0.0.1", sim_setup.server.port),
        {"a": sim_setup.cameras["a"]},
    )
    app.start()
    try:
        assert app.writer is not None
        for _ in range(200):
            if app.core is not None and app.core.camera_connected["a"]:
                break
            app.core.join(0.05)
        app.writer.wait_idle(5)
    finally:
        info = app.end()
    assert info is not None and info.cameras == before.cameras
    assert info.camera_settings["b"] == before.camera_settings["b"]


def test_another_camera_gives_a_warning(tmp_path: Path, sim_setup: SimSetup) -> None:
    app, events = start_app(tmp_path, sim_setup)
    crash(app)
    folder = session_folder(tmp_path)
    data = json.loads((folder / "session.json").read_text(encoding="utf-8"))
    data["cameras"]["b"].update(serial="OTHER")
    (folder / "session.json").write_text(json.dumps(data), encoding="utf-8")
    app, events = continue_app(folder, sim_setup)
    app.end()
    texts = [m.text for m in events.of(out.Message) if "is not the camera of" in m.text]
    assert len(texts) == 1 and texts[0].startswith("Camera B") and "OTHER" in texts[0]


# ------------------------------------------------------------ refusals


def start_error(params: SessionParams, sim: SimSetup) -> Exception:
    app = CaptureApp(params, TcpTransport("127.0.0.1", sim.server.port), sim.cameras)
    with pytest.raises(Exception) as caught:  # noqa: B017 - the caller checks the type
        app.start()
    assert app.end() is None
    return caught.value


def test_a_synthetic_session_does_not_continue(tmp_path: Path, sim_setup: SimSetup) -> None:
    mark = {"synthetic": {"generator": "flopshot-synth", "seed": 7}}
    synthetic = Session.create(tmp_path, "synthetic", extra=mark)
    real = Session.create(tmp_path, "real")
    for session, extra in ((synthetic, {}), (real, mark)):
        session.close()
        before = (session.folder / "session.json").read_bytes()
        params = SessionParams("x", tmp_path, extra=extra, continue_folder=session.folder)
        assert "cannot continue" in str(start_error(params, sim_setup))
        assert (session.folder / "session.json").read_bytes() == before
        SessionLock.acquire(session.folder).release()


def files_of(folder: Path) -> dict[str, bytes]:
    return {str(p.relative_to(folder)): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


def test_a_session_with_an_end_does_not_continue(tmp_path: Path, sim_setup: SimSetup) -> None:
    """``Session.open`` removes the end: the app refuses the session before it."""
    session = Session.create(tmp_path, "ended")
    info = session.end()
    session.close()
    (session.folder / "session.json.1a.tmp").write_text("{", encoding="utf-8")
    before = files_of(session.folder)
    error = start_error(SessionParams("x", None, continue_folder=session.folder), sim_setup)
    assert "cannot continue: it has an end" in str(error) and str(info.end_utc) in str(error)
    assert files_of(session.folder) == before
    SessionLock.acquire(session.folder).release()


def test_continue_with_a_relative_path(
    calibrated: Path, sim_setup: SimSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The data root is the parent folder of the session, also for the path "."."""
    monkeypatch.chdir(calibrated)
    app, events = start_app(
        calibrated.parent, sim_setup, params=SessionParams("x", None, continue_folder=Path("."))
    )
    assert app.core is not None and app.session is not None
    root = calibrated.parent.resolve()
    assert app.session.folder == root / calibrated.name and app.params.data_root == root
    assert app.core.calibration.calibration_root == root / "calibrations"
    app.end()
    texts = [m.text for m in events.of(out.Message)]
    assert check_session_calibration(calibrated).text in texts
    assert not [t for t in texts if "not in the store" in t or "No camera calibration" in t]


def test_a_failed_continue_leaves_the_session_open_for_the_next_try(
    tmp_path: Path, sim_setup: SimSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = Session.create(tmp_path, "s")
    params = SessionParams("x", None, continue_folder=session.folder)
    assert "in use" in str(start_error(params, sim_setup))
    session.close()

    def broken(folder: Path) -> None:
        raise OSError("disk error")

    monkeypatch.setattr("flopshot.core.app.read_earlier_records", broken)
    assert "disk error" in str(start_error(params, sim_setup))
    assert [s.folder for s in find_open_sessions(tmp_path)] == [session.folder]


# ------------------------------------------------------------ the session calibration


@pytest.fixture
def calibrated(tmp_path: Path) -> Path:
    """The folder of a session with one record and a good session calibration, no end."""
    from test_storage_factory import shot_record

    from flopshot.storage.writer import StorageWriter

    store_camera_calibration(tmp_path, 0.25)
    session = Session.create(tmp_path, "cal", computer="PC")
    add_calibration(session, "ok")
    record = shot_record(session.allocate_record("shot"))
    assert StorageWriter(session.folder, session.events).write_now(record).ok
    session.close()
    return session.folder


def store_camera_calibration(data_root: Path, baseline_m: float) -> str:
    """Make a camera calibration active. Returns its identifier (it depends on its values)."""
    store = data_root / "calibrations"
    camera = synthetic_camera_calibration(place(Arrangement(baseline_m, "toed"), 0.60).rig)
    save_camera_calibration(exact_result(camera), store, active=True)
    return active_id(data_root)


def active_id(data_root: Path) -> str:
    result = get_active_calibration_result(data_root / "calibrations")
    assert result is not None
    return result.calibration_id


def add_calibration(session: Session, status: str, number: int = 1) -> None:
    p = place(Arrangement(0.25, "toed"), 0.60)
    sc_id, camera_id = f"sc-2026-12-20-{number}", active_id(session.folder.parent)
    scal = dataclasses.replace(
        synthetic_session_calibration(
            p.geometry,
            p.rig,
            calibration_id=camera_id,
            session_calibration_id=sc_id,
            created_utc=datetime(2026, 12, 20, 12, number, tzinfo=UTC),
        ),
        status=status,  # type: ignore[arg-type]
    )
    image = np.full((80, 128), 9, np.uint8)
    save_session_calibration(
        session.folder,
        scal,
        reference_images={"a": image, "b": image},
        calibration_number=number,
        update_session_json=False,
    )
    update_session_calibration_info(session, camera_id, sc_id)


def reopen(folder: Path) -> Session:
    return Session.open(folder)


def test_a_good_session_calibration_can_be_used(calibrated: Path) -> None:
    check = check_session_calibration(calibrated)
    local = datetime(2026, 12, 20, 12, 1, tzinfo=UTC).astimezone()
    assert check.usable and check.session_calibration_id == SC_ID
    # The text tells what the files show, and what they cannot show (review A1).
    assert check.text.startswith(
        f"Session calibration of {local:%Y-%m-%d %H:%M}: no movement of the unit is recorded"
    )
    assert "is kept" not in check.text
    assert "between two shots before the stop is not recorded" in check.text
    assert "cannot know a movement while it was off" in check.text
    assert "does the movement check again after the continue" in check.text
    assert check.text.endswith("If the unit moved, do the session calibration again.")
    for image in (calibrated / "calibrations").glob("*_ref_*.png"):
        image.unlink()
    check = check_session_calibration(calibrated)
    assert check.usable and "the reference images are not there" in check.text
    assert "cannot do the movement check again" in check.text


def test_no_or_a_failed_session_calibration(calibrated: Path) -> None:
    empty = Session.create(calibrated.parent, "empty")
    empty.close()
    check = check_session_calibration(empty.folder)
    assert not check.usable and "no session calibration" in check.text
    session = reopen(calibrated)
    add_calibration(session, "fail", 2)  # the older good one does not apply
    session.close()
    check = check_session_calibration(calibrated)
    assert not check.usable and "failed" in check.text
    assert check.session_calibration_id == "sc-2026-12-20-2"


def test_the_newest_session_calibration_cannot_be_read(calibrated: Path) -> None:
    """An older one does not apply (review A2)."""
    session = reopen(calibrated)
    for number in (9, 10):
        add_calibration(session, "ok", number)
    session.close()
    assert check_session_calibration(calibrated).usable
    newest = "sc-2026-12-20-10"
    path = calibrated / "calibrations" / f"{newest}.json"
    text = path.read_text(encoding="utf-8")

    def refused() -> None:
        check = check_session_calibration(calibrated)
        assert not check.usable and check.session_calibration_id == newest
        assert check.text.endswith("cannot be read. Do the session calibration again.")

    path.write_text(text[: len(text) // 2], encoding="utf-8")
    refused()
    path.unlink()  # session.json still has its identifier
    refused()
    # A stop after the result file and before session.json: only the file tells it.
    path.write_text(text[: len(text) // 2], encoding="utf-8")
    data = json.loads((calibrated / "session.json").read_text(encoding="utf-8"))
    data["session_calibration_ids"] = [SC_ID, "sc-2026-12-20-9"]
    (calibrated / "session.json").write_text(json.dumps(data), encoding="utf-8")
    refused()
    for other in (SC_ID, "sc-2026-12-20-9"):  # no result file can be read
        (calibrated / "calibrations" / f"{other}.json").unlink()
    refused()


def test_another_or_a_lost_camera_calibration(calibrated: Path) -> None:
    root = calibrated.parent
    old, new = active_id(root), store_camera_calibration(root, 0.20)
    check = check_session_calibration(calibrated)
    assert not check.usable and f"before: {old}, now: {new}" in check.text
    for path in (root / "calibrations").rglob(f"*{old}*"):
        if path.is_file():
            path.unlink()
    check = check_session_calibration(calibrated)
    assert not check.usable and "cannot be read" in check.text


def test_a_movement_that_the_app_found_stays_after_the_continue(
    calibrated: Path, sim_setup: SimSetup
) -> None:
    record = calibrated / "records" / "0001_shot"
    save_record_movement(record, MovementStatus("moved", session_calibration_id="sc-2026-12-19-1"))
    assert check_session_calibration(calibrated).usable  # a movement of an earlier calibration
    save_record_movement(record, MovementStatus("moved", session_calibration_id=SC_ID))
    check = check_session_calibration(calibrated)
    assert not check.usable and "the unit moved" in check.text

    app, events = continue_app(calibrated, sim_setup)
    assert app.core is not None
    assert app.core.calibration.movement_status.movement == "moved"
    app.end()
    assert events.of(out.CalibrationStatusEvent)[0].movement == "moved"
    assert check.text in [m.text for m in events.of(out.Message)]


def test_the_core_uses_the_session_calibration_after_the_continue(
    calibrated: Path, sim_setup: SimSetup
) -> None:
    session = reopen(calibrated)
    update_session_calibration_state(session, True, "2026-12-20T12:02:00.000000Z")
    session.close()
    text = check_session_calibration(calibrated).text  # before the app writes the file (#629)
    app, events = continue_app(calibrated, sim_setup)
    status = events.of(out.CalibrationStatusEvent)[0]
    assert status.session_calibration_id == SC_ID and status.session_cal_active
    assert status.movement == "not_run"
    assert text in [m.text for m in events.of(out.Message)]
    # Each new record names the camera calibration of session.json (format section 5.1).
    record = read_shot(calibrated / "records" / "0001_shot")
    assert app.core is not None
    app.core.calibration.mark_record(record)
    assert record.extra["calibration_id"] == active_id(calibrated.parent)
    app.end()


def test_labels_of_the_disk_are_the_base_of_a_change(tmp_path: Path, sim_setup: SimSetup) -> None:
    """A change of labels.json between the crash and the continue is not lost."""
    from test_storage_factory import shot_record

    from flopshot.storage import labels as lb
    from flopshot.storage.labels import rewrite_labels
    from flopshot.storage.writer import StorageWriter

    session = Session.create(tmp_path, "s")
    record = shot_record(session.allocate_record("shot"))
    assert StorageWriter(session.folder, session.events).write_now(record).ok
    session.close()
    path = session.folder / "records" / "0001_shot"
    utc = "2026-12-20T19:40:00.000000Z"
    rewrite_labels(path, lb.set_field(read_labels(path), "note", "of the browser", "browser", utc))
    app, events = continue_app(session.folder, sim_setup)
    app.command(cmd.ToggleReport("false_trigger"))
    (changed,) = events.wait(out.LabelsChanged)
    # The record is on the disk: the change does not wait for it, and the text tells it.
    assert not changed.queued and changed.text == "false_trigger: record 1"
    app.end()
    labels = read_labels(path)
    assert labels.note == "of the browser" and labels.false_trigger
