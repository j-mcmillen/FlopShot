"""The storage parts of the tee watcher (issues #53 and #54): the object ``tee`` in shot.json
and labels.json, the history source "auto" and the session settings ``settings.tee_watch``."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from conftest import EXAMPLE

from flopshot.storage import labels as lab
from flopshot.storage.model import Labels, ShotRecord, TeeInfo, tee_of
from flopshot.storage.reader import read_labels, read_session, read_shot
from flopshot.storage.session import Session
from flopshot.storage.tee import (
    TEE_SETTINGS_KEY,
    read_tee_settings,
    tee_settings_from_json,
    tee_settings_to_json,
    with_tee_settings,
)
from flopshot.teewatch.types import TeeWatchConfig, TeeZone

UTC = "2026-12-08T20:00:00.000000Z"
INFO = TeeInfo("open", True, -3.2, 1.0, 1.4, None, None, None)
DONE = TeeInfo("open", True, -3.2, 1.0, 1.4, "gone", "No ball in the zone in 10 frames", 10)


def test_tee_info_round_trip() -> None:
    d = DONE.to_json()
    assert d == {
        "gate": "open",
        "lit": True,
        "ready_dx_mm": -3.2,
        "ready_dy_mm": 1.0,
        "still_s": 1.4,
        "gone": "gone",
        "gone_reason": "No ball in the zone in 10 frames",
        "gone_frames": 10,
    }
    assert TeeInfo.from_json(d) == DONE
    assert TeeInfo.from_json(INFO.to_json()) == INFO
    assert TeeInfo.from_json(None) is None and TeeInfo.from_json([1]) is None
    later = TeeInfo.from_json({**d, "new_field": 5})
    assert later is not None and later.to_json()["new_field"] == 5  # unknown fields stay


def test_labels_tee_round_trip_and_old_labels() -> None:
    labels = lab.new_labels("7i", "normal", None, UTC).with_tee(DONE)
    d = labels.to_json()
    assert d["tee"]["gone"] == "gone"
    back = Labels.from_json(d)
    assert back.tee == DONE and back == labels
    old = Labels.from_json({k: v for k, v in d.items() if k != "tee"})
    assert old.tee is None and "tee" not in old.to_json()
    assert back.with_tee(None).tee is None


def _example_record(tmp_path: Path) -> Path:
    folder = tmp_path / "session"
    shutil.copytree(EXAMPLE, folder)
    data = read_session(folder)
    return next(r.path for r in data.records if r.kind == "shot")


def test_shot_json_tee_round_trip_and_old_records(tmp_path: Path) -> None:
    path = _example_record(tmp_path)
    old = read_shot(path)
    assert old.tee is None and tee_of(old) is None  # an old record without tee still reads
    assert "tee" not in old.to_json()
    d = old.to_json()
    d["tee"] = INFO.to_json()
    rec = ShotRecord.from_json(d)
    assert rec.tee == INFO and rec.to_json()["tee"] == INFO.to_json()
    assert "tee" not in rec.extra
    # labels.json is newer: it wins.
    rec.labels = Labels().with_tee(DONE)
    assert tee_of(rec) == DONE
    bad = ShotRecord.from_json({**d, "tee": "x"})
    assert bad.tee is None and bad.to_json()["tee"] == "x"


def test_labels_json_on_disk_keeps_tee(tmp_path: Path) -> None:
    path = _example_record(tmp_path)
    labels = read_labels(path).with_tee(DONE)
    lab.rewrite_labels(path, labels)
    assert json.loads((path / "labels.json").read_text("utf-8"))["tee"]["gone_frames"] == 10
    again = read_labels(path)
    assert again.tee == DONE
    # A change of the user (the browser) keeps the object.
    changed = lab.set_field(again, "club", "PW", lab.BROWSER, UTC)
    assert changed.tee == DONE


def test_auto_source_and_undo() -> None:
    labels = lab.new_labels("7i", "normal", "Justin", UTC)
    auto = lab.set_field(labels, "reports.false_trigger", True, lab.AUTO, UTC)
    assert auto.false_trigger and auto.history[-1].source == "auto"
    undone = lab.undo(auto, "2026-12-08T20:00:01.000000Z")
    assert not undone.false_trigger and undone.history[-1].source == "key"
    redone = lab.undo(undone, "2026-12-08T20:00:02.000000Z")
    assert redone.false_trigger
    # Key F (toggle) removes it as well.
    assert not lab.toggle_report(auto, "false_trigger", lab.KEY, UTC).false_trigger
    with pytest.raises(ValueError):
        lab.set_field(labels, "club", "PW", "capture", UTC)
    assert Labels.from_json(auto.to_json()).history[-1].source == "auto"


def test_session_settings_round_trip(tmp_path: Path) -> None:
    config = TeeWatchConfig(
        zones={"a": TeeZone(640.0, 520.0, 60.0), "b": TeeZone(600.0, 500.5, 55.0)},
        still_s=1.5,
        lit=False,
        flash_min_delta=10.0,
    )
    d = tee_settings_to_json(True, config)
    assert d["enabled"] is True and d["zones"]["b"] == {"cx": 600.0, "cy": 500.5, "r": 55.0}
    enabled, back, problems = tee_settings_from_json(json.loads(json.dumps(d)))
    assert enabled and back == config and problems == []
    session = Session.create(tmp_path, "tee")
    session.update(extra=with_tee_settings(session.info.extra, True, config))
    session.close()
    data = json.loads((session.folder / "session.json").read_text("utf-8"))
    assert data["settings"][TEE_SETTINGS_KEY]["still_s"] == 1.5
    info = read_session(session.folder).info
    stored = read_tee_settings(info)
    assert stored is not None and stored[0] is True and stored[1] == config


def test_session_settings_bad_values_and_absent() -> None:
    assert tee_settings_from_json(None) == (False, TeeWatchConfig(), [])
    enabled, config, problems = tee_settings_from_json(
        {
            "enabled": "yes",
            "zones": {"a": {"cx": 1, "cy": 2, "r": -1}, "c": {"cx": 1, "cy": 2, "r": 3}},
            "still_s": "x",
            "ball_r_min_px": 100.0,
        }
    )
    assert not enabled and config.zones == {} and config.still_s == 1.0
    assert config.ball_r_min_px == TeeWatchConfig().ball_r_min_px
    assert len(problems) == 5
    _, _, problems = tee_settings_from_json("off")
    assert problems


def test_tee_settings_reference_radius_and_image_sizes(tmp_path: Path) -> None:
    """Review M2/m3 (the shared fields): stored, read back; old files read as empty; bad
    values are left out with a text."""
    config = TeeWatchConfig(
        zones={"a": TeeZone(640, 520, 60)},
        ball_r_ref_px={"a": 21.5, "b": 19.0},
        image_sizes={"a": (1280, 800)},
    )
    d = tee_settings_to_json(True, config)
    assert d["ball_r_ref_px"] == {"a": 21.5, "b": 19.0}
    assert d["image_sizes"] == {"a": [1280, 800]}
    enabled, back, problems = tee_settings_from_json(json.loads(json.dumps(d)))
    assert enabled and back == config and problems == []
    old = {k: v for k, v in d.items() if k not in ("ball_r_ref_px", "image_sizes")}
    _, back, problems = tee_settings_from_json(old)
    assert back.ball_r_ref_px == {} and back.image_sizes == {} and problems == []
    bad = dict(d, ball_r_ref_px={"a": -1, "c": 3}, image_sizes={"a": [0, 5], "b": "x"})
    _, back, problems = tee_settings_from_json(bad)
    assert back.ball_r_ref_px == {} and back.image_sizes == {} and len(problems) == 4


def test_camera_delays_in_session_json(tmp_path: Path) -> None:
    from flopshot.storage.tee import (
        camera_delays_from_json,
        latest_camera_delays,
        read_camera_delays,
        with_camera_delays,
    )

    assert camera_delays_from_json({"a": 30.2, "b": -1, "c": 3, "x": "y"}) == {"a": 30.2}
    assert camera_delays_from_json(None) == {}
    older = Session.create(tmp_path, "older")
    older.update(extra=with_camera_delays(older.info.extra, {"a": 31.0}))
    older.update(extra=with_tee_settings(older.info.extra, True, TeeWatchConfig()))
    assert read_camera_delays(older.info) == {"a": 31.0}  # the tee settings keep it
    older.close()
    newer = Session.create(tmp_path, "newer")
    assert latest_camera_delays(tmp_path, exclude=newer.folder) == {"a": 31.0}
    assert latest_camera_delays(tmp_path / "missing") == {}
    newer.close()
