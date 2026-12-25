"""The problem report (issue #423): the entries, the zip and the removal of personal data.

All names and folders are invented. The sessions are copies in temporary folders.
"""

from __future__ import annotations

import ast
import base64
import json
import logging
import re
import shutil
import string
import zipfile
from datetime import UTC, datetime
from pathlib import Path

import pytest
from helpers import EXAMPLE
from integration_rig import SimSetup, session_folder, start_app

from flopshot import applog
from flopshot import problemreport as pr
from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.link.protocol import dumps_record
from flopshot.sim.radar import SyntheticRadar, sample_index
from flopshot.sim.records import ShotRun, shot_records
from flopshot.sim.settings import default_settings
from flopshot.storage import names
from flopshot.storage.model import SessionNotes
from flopshot.storage.session import Session

HOME = "C:\\Users\\Alex Stone"
ME = {"user_names": ["alexs"], "homes": [HOME], "computers": ["BAY-7"]}
NOW = datetime(2026, 12, 24, 10, 30, 5, tzinfo=UTC)


#: The line ends of a log file: the log handler writes the line end of the system. Each system
#: tests the two of them.
LINE_ENDS = [pytest.param("\n", id="lf"), pytest.param("\r\n", id="crlf")]


def write_log(path: Path, text: str, eol: str) -> None:
    path.write_bytes(text.replace("\n", eol).encode("utf-8"))


def scrubber(*players: str, **changes: object) -> pr.Scrubber:
    values: dict = {"users": ["alexs"], "homes": [HOME], "computers": ["BAY-7"], **changes}
    return pr.Scrubber(players, **values)


def edit(path: Path, **changes: object) -> None:
    data = json.loads(path.read_text("utf-8"))
    data.update(changes)
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False), "utf-8")


@pytest.fixture
def session(tmp_path: Path) -> Path:
    """A session with 7 shot records. Two records have a second player."""
    folder = tmp_path / "data" / EXAMPLE.name
    shutil.copytree(EXAMPLE, folder)
    records = folder / names.RECORDS_DIR
    for number in range(2, 8):
        shutil.copytree(records / "0001_shot", records / f"{number:04d}_shot")
    edit(
        folder / names.SESSION_JSON,
        players=["Jordan", "Zoë Quill"],
        computer="BAY-7",
        notes={"text": f"Jordan moved the light. Files in {HOME}\\FlopShot. alexs"},
    )
    for number in (6, 7):
        edit(
            records / f"{number:04d}_shot" / names.LABELS_JSON,
            player="Zoë Quill",
            note="ZOË QUILL hit it low, Jordan saw it",
        )
    with (folder / names.EVENTS_JSONL).open("a", encoding="utf-8") as f:
        text = f"cannot write {HOME}\\FlopShot\\x on BAY-7"
        f.write(json.dumps({"utc": "x", "type": "error", "text": text}) + "\n")
        f.write('{"utc": "x", "text": "C:\\\\Users\\\\Alex Stone\\\\Flop')  # the app stopped here
    return folder


def options(session: Path | None, **changes: object) -> pr.ReportOptions:
    values: dict = {"session_dir": session, "now": NOW, **ME, **changes}
    if session is not None and "records" not in changes:
        values["records"] = pr.last_records(session)
    return pr.ReportOptions(**values)


def names_of(entries: list[pr.ReportEntry]) -> list[str]:
    return [e.name for e in entries if e.included]


def read_zip(path: Path) -> dict[str, bytes]:
    with zipfile.ZipFile(path) as archive:
        assert archive.testzip() is None
        assert len(set(archive.namelist())) == len(archive.namelist())
        return {name: archive.read(name) for name in archive.namelist()}


# ---------------------------------------------------------------- plan


def test_the_default_records_are_the_last_five(session: Path) -> None:
    assert pr.last_records(session) == [f"{n:04d}_shot" for n in (7, 6, 5, 4, 3)]
    assert pr.last_records(session, 2) == ["0007_shot", "0006_shot"]


def test_the_plan_with_and_without_images(session: Path) -> None:
    record = "session/records/0007_shot"
    texts = ["analysis.json", "labels.json", "link.txt", "shot.json"]
    images = ["cam_a_0.png", "cam_b_0.png", "radar.npy"]
    with_images = names_of(pr.plan(options(session, records=["0007_shot"], images=True)))
    assert with_images == [
        "report.json",
        "versions.txt",
        "cameras.json",
        "settings.json",
        "session/session.json",
        "session/events.jsonl",
        *(f"{record}/{n}" for n in sorted([*texts, *images])),
    ]
    without = names_of(pr.plan(options(session, records=["0007_shot"])))
    assert set(with_images) - set(without) == {f"{record}/{n}" for n in images}


def test_only_the_selected_records_and_no_other_path(session: Path) -> None:
    records = ["0002_shot", "../../../0001_shot", "..", "0002_shot"]
    found = names_of(pr.plan(options(session, records=records)))
    assert {n.split("/")[2] for n in found if n.startswith("session/records/")} == {"0002_shot"}


def test_the_plan_writes_nothing(session: Path, tmp_path: Path) -> None:
    before = {p: p.stat().st_mtime_ns for p in tmp_path.rglob("*")}
    pr.plan(options(session, images=True))
    assert {p: p.stat().st_mtime_ns for p in tmp_path.rglob("*")} == before


def test_no_session(tmp_path: Path) -> None:
    entries = pr.plan(options(None))
    assert names_of(entries) == ["report.json", "versions.txt", "cameras.json", "settings.json"]
    found = read_zip(pr.write(entries, tmp_path / "r.zip"))
    assert json.loads(found["report.json"])["session"] is None
    assert b"numpy" in found["versions.txt"] and b"Python" in found["versions.txt"]
    assert pr.newest_session(tmp_path / "missing") is None
    assert pr.last_records(tmp_path / "missing") == []


def test_a_damaged_session_gives_notes_not_an_exception(session: Path, tmp_path: Path) -> None:
    (session / names.EVENTS_JSONL).unlink()
    text = (session / names.SESSION_JSON).read_text("utf-8")
    (session / names.SESSION_JSON).write_text(text[: text.index('"notes"') + 60], "utf-8")
    record = session / names.RECORDS_DIR / "0007_shot"
    (record / names.SHOT_JSON).unlink()
    (record / names.LABELS_JSON).write_bytes(b'\xff\xfe{"player": "Zo')
    entries = pr.plan(options(session, records=["0007_shot", "0099_shot"], images=True))
    notes = {e.name: e.note for e in entries if not e.included}
    assert set(notes) == {
        "session/events.jsonl",
        "session/records/0007_shot/shot.json",
        "session/records/0099_shot",
    }
    assert all("not in the report" in n for n in notes.values())
    found = read_zip(pr.write(entries, tmp_path / "r.zip"))
    assert {e["name"] for e in json.loads(found["report.json"])["not_included"]} == set(notes)
    session_text = found["session/session.json"].decode()
    assert "Jordan" not in session_text and "Quill" not in session_text
    assert "BAY-7" not in session_text


def test_an_open_session_with_a_partial_record(tmp_path: Path) -> None:
    session = Session.create(tmp_path, "driver", players=["Jordan"], notes=SessionNotes())
    try:
        partial = session.records_dir / "0001_shot.partial"
        shutil.copytree(EXAMPLE / "records" / "0001_shot", partial)
        (partial / names.SHOT_JSON).unlink()
        assert pr.newest_session(tmp_path) == session.folder
        assert pr.last_records(session.folder) == ["0001_shot.partial"]
        entries = pr.plan(options(session.folder, images=True))
        assert any("not complete" in e.note for e in entries)
        # The app completes the record between the plan and the write.
        partial.rename(session.records_dir / "0001_shot")
        found = read_zip(pr.write(entries, tmp_path / "r.zip"))
        assert "session/records/0001_shot.partial/cam_a_0.png" in found
        assert "problems.txt" not in found
        session.set_players(["Jordan", "Sam"])  # the session is still open and usable
    finally:
        session.close()


def test_a_file_that_goes_away_after_the_plan(session: Path, tmp_path: Path) -> None:
    entries = pr.plan(options(session, records=["0007_shot"]))
    (session / "records" / "0007_shot" / names.LINK_TXT).unlink()
    found = read_zip(pr.write(entries, tmp_path / "r.zip"))
    assert b"link.txt" in found["problems.txt"]
    assert str(tmp_path).encode() not in found["problems.txt"]


def test_the_sessions_newest_first(tmp_path: Path) -> None:
    for name in ("2026-12-01_100000_a", "2026-12-20_090000_b", "calibrations"):
        (tmp_path / name).mkdir()
    assert [p.name for p in pr.sessions(tmp_path)] == ["2026-12-20_090000_b", "2026-12-01_100000_a"]


# ---------------------------------------------------------------- logs


def test_the_log_files_of_three_runs(tmp_path: Path) -> None:
    files = [
        "flopshot-20261224T100000Z-p50.log",
        "flopshot-20261224T100000Z-p50.log.1",
        "flopshot-20261224T100000Z-p50.log.2",
        "flopshot-20261224T100000Z-p50.fault.log",
        "flopshot-20261224T090000Z-p1200.log",
        "flopshot-20261224T090000Z-p99.log",
        "flopshot-20261223T090000Z-p7.log",
        "flopshot-20261225T090000Z-p8.log",
        "other.log",
        "flopshot-notes.log",
    ]
    for name in files:
        (tmp_path / name).write_text("x", "utf-8")
    newest = [p.name for p in pr.select_log_files(tmp_path)]
    assert newest == ["flopshot-20261225T090000Z-p8.log", *files[:3], files[3], files[4]]
    # A second app that started later is not one of "this run and 2 before".
    own = [p.name for p in pr.select_log_files(tmp_path, current=tmp_path / files[0])]
    assert own == [*files[:4], files[4], files[5]]
    assert pr.select_log_files([tmp_path / n for n in files], 1) == [tmp_path / files[7]]
    assert pr.select_log_files(tmp_path / "missing") == []


@pytest.mark.parametrize("eol", LINE_ENDS)
def test_the_logs_are_in_the_zip_without_personal_data(tmp_path: Path, eol: str) -> None:
    log = tmp_path / "flopshot-20261224T100000Z-p50.log"
    write_log(log, f"INFO data root {HOME}\\FlopShot\\data on BAY-7\n" * 3000, eol)
    missing = tmp_path / "flopshot-20261224T090000Z-p1.log"
    entries = pr.plan(options(None, log_files=[log, missing]))
    found = read_zip(pr.write(entries, tmp_path / "r.zip"))
    line = f"INFO data root <home>\\FlopShot\\data on computer{eol}"
    assert found[f"logs/{log.name}"].decode() == line * 3000
    assert f"logs/{missing.name}" not in found


@pytest.mark.parametrize("eol", LINE_ENDS)
def test_the_settings_in_the_first_lines_of_the_logs(
    session: Path, tmp_path: Path, eol: str
) -> None:
    """The names of the settings of this run and of an older run, with the numbers of the
    session files, and the location."""
    start = "2026-12-24T10:00:00.123Z INFO MainThread flopshot.applog: settings: "
    new = tmp_path / "flopshot-20261224T100000Z-p50.log"
    write_log(
        new,
        f"{start}players = 'Kim,Jordan'\n{start}player = 'Kim'\n"
        f"{start}location = 'Bay 9, Hill St'\n"
        f"{start}name = 'evening'\nWARNING the label of kim: zoë quill\n",
        eol,
    )
    old = tmp_path / "flopshot-20261223T100000Z-p50.log"
    write_log(
        old,
        f"{start}players = ['Pat', \"O'Neil\"]\n{start}location = ''\n{start}player = None\n"
        "Pat and O'Neil\n",
        eol,
    )
    settings = {"players": "Kim,Jordan", "player": "Kim", "location": "Bay 9, Hill St"}
    entries = pr.plan(options(session, settings=settings, log_files=[new, old]))
    found = read_zip(pr.write(entries, tmp_path / "r.zip"))
    # The session has player 1 (Jordan) and player 2 (Zoë Quill).
    assert found[f"logs/{new.name}"].decode().split(eol) == (
        f"{start}players = player 3, player 1\n{start}player = player 3\n"
        f"{start}location = <location>\n{start}name = 'evening'\n"
        "WARNING the label of player 3: player 2\n"
    ).split("\n")
    assert found[f"logs/{old.name}"].decode().split(eol) == (
        f"{start}players = player 4, player 5\n{start}location = ''\n{start}player = None\n"
        "player 4 and player 5\n"
    ).split("\n")
    assert json.loads(found["settings.json"]) == {
        "players": "player 3,player 1",
        "player": "player 3",
        "location": "<location>",
    }


# ---------------------------------------------------------------- the zip


def test_the_zip_has_the_entries_of_the_plan(session: Path, tmp_path: Path) -> None:
    entries = pr.plan(options(session, images=True))
    steps: list[tuple[int, int]] = []
    target = tmp_path / "out" / "r.zip"
    target.parent.mkdir()
    target.write_bytes(b"old")
    written = pr.write(entries, target, progress=lambda done, n: steps.append((done, n)))
    assert written == target
    found = read_zip(target)
    assert list(found) == names_of(entries)
    assert steps[-1] == (len(found), len(found))
    assert [p.name for p in target.parent.iterdir()] == ["r.zip"]
    record = session / "records" / "0007_shot"
    for name in ("cam_a_0.png", "radar.npy"):
        assert found[f"session/records/0007_shot/{name}"] == (record / name).read_bytes()
    report = json.loads(found["report.json"])
    assert report["utc"] == "2026-12-24T10:30:05Z"
    assert [e["name"] for e in report["entries"]] == list(found)[1:]


def test_no_file_stays_when_the_write_fails(tmp_path: Path) -> None:
    def stop(_done: int, _total: int) -> None:
        raise OSError("disk full")

    with pytest.raises(OSError, match="disk full"):
        pr.write(pr.plan(options(None)), tmp_path / "r.zip", progress=stop)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("eol", LINE_ENDS)
def test_no_personal_data_in_any_text_of_the_zip(session: Path, tmp_path: Path, eol: str) -> None:
    settings = {
        "players": "Jordan,Zoë Quill,Kim",
        "firmware/last_folder": f"{HOME}\\Downloads",
        "vlm": json.dumps({"api_key": "sk-very-secret", "folder": f"{HOME}\\x"}),
        "service_token": "abcdef123456",
    }
    log = tmp_path / "flopshot-20261224T100000Z-p50.log"
    write_log(
        log,
        f"open {HOME}\\a\nopen {HOME.lower()}/b\n{HOME!r}\nkey sk-very-secret, abcdef123456\n"
        "SessionParams(players=('Jordan', 'Kim'), player='Zoë Quill')\n",
        eol,
    )
    found = read_zip(
        pr.write(
            pr.plan(options(session, images=True, settings=settings, log_files=[log])),
            tmp_path / "r.zip",
        )
    )
    checked = 0
    for name, data in found.items():
        if Path(name).suffix in pr.RAW_SUFFIXES:
            continue
        checked += 1
        text = data.decode("utf-8").casefold()
        for bad in ("alex", "stone", "users", "bay-7", "jordan", "quill", "zoë", "kim", "secret"):
            assert bad not in text or (name == "report.json" and bad == "users"), (name, bad)
        assert "abcdef123456" not in text
        if name.endswith(".json"):
            json.loads(data)
    assert checked > 20
    assert json.loads(found["settings.json"])["service_token"] == "<set>"
    assert json.loads(found["settings.json"])["players"] == "player 1,player 2,player 3"


def test_a_player_has_the_same_number_in_all_files(session: Path, tmp_path: Path) -> None:
    found = read_zip(pr.write(pr.plan(options(session)), tmp_path / "r.zip"))
    assert json.loads(found["session/session.json"])["players"] == ["player 1", "player 2"]
    first = json.loads(found["session/records/0003_shot/labels.json"])
    second = json.loads(found["session/records/0007_shot/labels.json"])
    assert (first["player"], second["player"]) == ("player 1", "player 2")
    assert first["history"][2]["new"] == "player 1" and first["club"] == "7i"
    assert second["note"] == "player 2 hit it low, player 1 saw it"


def test_the_serial_numbers_of_the_cameras(session: Path, tmp_path: Path) -> None:
    cameras = {
        "a": {"name": "U20CAM", "path": "usb-1", "serial": "0001"},
        "b": {
            "name": "U20CAM",
            "path": "usb#XK7731Q9",
            "serial": "XK7731Q9",
            "settings": {"usb_id": "32E4:9281"},
        },
    }
    edit(session / names.SESSION_JSON, cameras=cameras)
    found = read_zip(pr.write(pr.plan(options(session)), tmp_path / "r.zip"))
    listed = json.loads(found["cameras.json"])["cameras"]
    assert [c["serial"] for c in listed] == ["camera a", "camera b"]
    assert [c["model"] for c in listed] == ["not known", "Innomaker U20CAM-9281M"]
    assert [c["name"] for c in listed] == ["U20CAM", "U20CAM"]
    assert b"XK7731Q9" not in found["session/session.json"]
    # A short serial number changes only its own field: it can also be a record number.
    assert scrubber(serials={"0001": "camera a"}).text("record 0001") == "record 0001"


# ---------------------------------------------------------------- scrub


@pytest.mark.parametrize(
    ("text", "clean"),
    [
        ("C:\\Users\\Alex Stone\\FlopShot", "<home>\\FlopShot"),
        ("c:\\users\\ALEX STONE\\FlopShot", "<home>\\FlopShot"),
        ("C:/Users/Alex Stone/FlopShot", "<home>/FlopShot"),
        ("'C:\\\\Users\\\\Alex Stone\\\\FlopShot'", "'<home>\\\\FlopShot'"),
        ("file:///C:/Users/Alex%20Stone/a.txt", "file:///<home>/a.txt"),
        ("in C:\\Users\\Alex Stone", "in <home>"),
        ("in C:\\Users\\Alex Stone.", "in <home>."),
        ("C:\\Users\\Alex Stonehouse\\x", "<home>\\x"),
        ("D:\\Users\\kim\\x and C:\\Windows", "<home>\\x and C:\\Windows"),
        ("C:\\Users\\Kim Lee\\x", "<home>\\x"),
        ("C:\\Users\\ALEXST~1\\AppData", "<home>\\AppData"),
        ("('C:\\\\Users\\\\kim', 'D:\\\\x')", "('<home>', 'D:\\\\x')"),
        ("C:\\Users\\Public\\x", "C:\\Users\\Public\\x"),
        ("/home/kim/FlopShot", "<home>/FlopShot"),
        ("/home/kim, /usr/lib", "<home>, /usr/lib"),
        ("/Users/kim/FlopShot", "<home>/FlopShot"),
        ("/mnt/c/Users/kim/x", "/mnt/c<home>/x"),
        ("D:\\work\\alexs\\x", "D:\\work\\<user>\\x"),
        ("login ALEXS failed", "login <user> failed"),
        ("alexs@bay-7", "<user>@computer"),
        ("line\\nalexs", "line\\n<user>"),
        ("alexsander, malexs", "alexsander, malexs"),
        ("http://bob:pw@host/x", "http://<set>@host/x"),
        ("the data root /srv/data", "the data root /srv/data"),
    ],
)
def test_the_forms_of_the_paths_and_names(text: str, clean: str) -> None:
    assert scrubber().text(text) == clean
    # The same text as a value of a JSON file.
    result = json.loads(scrubber().json_text(json.dumps({"note": text})))
    assert result == {"note": clean}


def test_the_function_scrub() -> None:
    text = pr.scrub(
        "/home/alex/x Jordan alex", ["Jordan"], users=["alex"], homes=["/home/alex"], computers=[]
    )
    assert text == "<home>/x player 1 <user>"


def test_a_short_user_name_changes_only_whole_words_and_path_parts() -> None:
    s = scrubber(users=["al"], homes=["C:\\Users\\al"])
    assert s.text("C:\\Users\\al\\x C:\\Users\\alice\\y") == "<home>\\x <home>\\y"
    assert (
        s.text("D:\\AL\\x, al: normal calibration, Al")
        == "D:\\<user>\\x, <user>: normal calibration, Al"
    )


@pytest.mark.parametrize("user", ["root", "admin", "User"])
def test_a_usual_account_name_changes_only_the_user_folder(user: str) -> None:
    s = scrubber(users=[user], homes=[f"/{user}"])
    text = "the data root, the user, admin"
    assert s.text(text) == text
    assert s.text(f"open /{user}/FlopShot in data/{user}/x") == (
        f"open <home>/FlopShot in data/{user}/x"
    )


def test_the_player_names_in_a_text() -> None:
    s = scrubber("Jordan Lee", "Jo", "José", "jordan")
    assert s.text("JORDAN LEE, Jordan, Lee") == "player 1, player 4, player 1"
    assert s.text("Jo and jo, Jose\u0301, jos\\u00e9") == "player 2 and jo, player 3, player 3"
    assert s.text("data\\2026-12-24_101010_jordan-lee-iron") == (
        "data\\2026-12-24_101010_player 1-iron"
    )


def test_a_player_name_that_is_a_word_of_the_format() -> None:
    """The names of the fields and the codes stay; the player field changes always."""
    s = scrubber("player", "Pass", "J")
    labels = {
        "player": "J",
        "verdict": "pass",
        "n": 1.50,
        "note": "J, pass",
        "history": [{"field": "player", "old": "J", "new": "Pass"}],
        "played": {"player": "flopshot-sim"},
    }
    found = json.loads(s.json_text(json.dumps(labels)))
    assert found["player"] == "player 3" and found["verdict"] == "pass"
    assert found["note"] == "J, player 2"  # one letter: only in the player fields
    assert found["history"] == [{"field": "player", "old": "player 3", "new": "player 2"}]
    assert found["played"] == {"player": "flopshot-sim"}
    assert s.text('{"pass": "Pass"}') == '{"pass": "player 2"}'


def test_json_without_personal_data_does_not_change() -> None:
    shot = (EXAMPLE / "records" / "0001_shot" / names.SHOT_JSON).read_text("utf-8")
    assert scrubber("Jordan").json_text(shot) == shot


def test_a_damaged_json_text_loses_the_names_too() -> None:
    text = '{"a": "x, "text": "Jordan in C:\\\\Users\\\\Alex Stone\\\\x'
    clean = scrubber("Jordan").json_text(text)
    assert "Jordan" not in clean and "Alex" not in clean


def test_an_entry_of_another_caller_is_never_written_with_the_user_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(pr, "system_homes", lambda: ["/home/alexs"])
    monkeypatch.setattr(pr, "system_user_names", lambda: ["alexs"])
    path = tmp_path / "a.txt"
    path.write_text("alexs", "utf-8")
    entries = [
        pr.ReportEntry("a.txt", path, None, 5, ""),
        pr.ReportEntry("b.txt", None, "/home/alexs/x", 5, ""),
    ]
    assert read_zip(pr.write(entries, tmp_path / "r.zip")) == {
        "a.txt": b"<user>",
        "b.txt": b"<home>/x",
    }


# ---------------------------------------------------------------- forms of a known name


@pytest.mark.parametrize(
    "text",
    [
        "José Núñez",
        "Jose Nunez",
        "JOSE NUNEZ",
        "jose_nunez",
        "José_Núñez",
        "jose-nunez",
        "Jose%20Nunez",
        "Jos%C3%A9%20N%C3%BA%C3%B1ez",
        "jos\\u00e9 n\\u00fa\\u00f1ez",
        "Nunez",
        "NÚÑEZ",
        "Núñez",
        "NUNEZ",
        "JOSE",
    ],
)
def test_the_forms_of_a_player_name(text: str) -> None:
    s = scrubber("Zed Quimby", "José Núñez")
    for around in ("{}", "D:\\golf\\{}\\x", "file:///D:/a%20{}%20b", "({}).", "x_{}_2"):
        assert s.text(around.format(text)) == around.format("player 2")
        found = json.loads(s.json_text(json.dumps({"note": around.format(text)})))
        assert found == {"note": around.format("player 2")}


def test_other_forms_of_names() -> None:
    s = scrubber("Zed Quimby", "Søren Łuk", users=["John Doe"], homes=["C:\\Users\\John Doe"])
    assert s.text("QUIMBY Quimby zed_quimby zed%20quimby zed quimby Zed+quimby") == (
        " ".join(["player 1"] * 6)
    )
    assert s.text("Soren Luk, SØREN, Luk, soren luk") == ", ".join(["player 2"] * 4)
    assert s.text("D:\\John_Doe\\x john%20doe JOHN-DOE") == "D:\\<user>\\x <user> <user>"
    # The limits of section 12.2.
    assert s.text("John moved the tee, quimbyfan") == "John moved the tee, quimbyfan"


@pytest.mark.parametrize(
    ("player", "text", "clean"),
    [
        ("Rose Field", "Field saw the field, FIELD, rose field", "# saw the field, #, #"),
        ("Joe Bridge", "E flopshot.ui.bridge: Bridge, BRIDGE", "E flopshot.ui.bridge: #, #"),
        ("Ann Storage", "E flopshot.storage.session: x", "E flopshot.storage.session: x"),
        ("Sam Wall", "the wall is wet, joe_wall, sam_wall", "the wall is wet, joe_wall, #"),
        ("Kim Impact", "impact_time, Impact_time, kim-impact", "impact_time, #_time, #"),
        ("Joe Post", "post 3 restart", "post 3 restart"),
        ("Zed Quimby", "quimby, zed, Zed, QuimBy", "quimby, zed, #, #"),
        # The first letter in each of its forms: accents, no accents, JSON and URL.
        ("Ana Élan", "élan, elan, e\u0301lan, \\u00e9lan, %C3%A9lan", None),
        ("Ana Élan", "Élan ELAN E\u0301LAN \\u00c9lan %C3%89lan", "# # # # #"),
        # "bridge" is the complete folder name of this player, but only a part of the name.
        ("李 Bridge", "flopshot.ui.bridge, Bridge, 李 bridge", "flopshot.ui.bridge, #, #"),
        ("bridge", "flopshot.ui.bridge", "flopshot.ui.#"),  # a complete name: section 12.2
    ],
)
def test_a_part_of_a_name_changes_only_with_a_capital_letter(
    player: str, text: str, clean: str | None
) -> None:
    """In small letters it is possibly a usual word, a logger or a name of the format."""
    wanted = text if clean is None else clean.replace("#", "player 1")
    s = scrubber(player)
    assert s.text(text) == wanted
    assert json.loads(s.json_text(json.dumps({"note": text}))) == {"note": wanted}


def simulated_link_text() -> str:
    """The lines of ``link.txt`` for 5 shots of the simulated controller."""
    lines = []
    for number in range(1, 6):
        at_us = 10_000_000 * number
        run = ShotRun(number, "radar", at_us, at_us, None, 0, default_settings(), 14_000)
        radar = SyntheticRadar(number)
        radar.add_swing(sample_index(at_us))
        records = shot_records(
            run, radar, now_us=at_us + 200_000, aborted=False, cameras=True, ignored_triggers=0
        )
        lines += [dumps_record(r) + "\n" for r in records]
    return "".join(lines)


DOCS = Path(__file__).resolve().parents[2] / "docs"
#: A word in small letters of 3 letters or more, also in ``impact_time``.
SMALL_WORD = re.compile(r"(?<![^\W_])[a-z]{3,}(?![^\W_])")


def words_of_the_formats() -> set[str]:
    """The words of the fixed values and names (the code texts) of the two format documents."""
    files = (DOCS / "shot-record-format.md", DOCS / "controller-link.md")
    code = [
        part
        for file in files
        for part in re.findall(r"(?s)```.*?```|`[^`\n]+`", file.read_text("utf-8"))
    ]
    return set(SMALL_WORD.findall("\n".join(code)))


def logger_names() -> list[str]:
    """The module names of the package: each module uses its name as the name of its logger."""
    package = Path(pr.__file__).parent
    files = [p.relative_to(package.parent).with_suffix("") for p in package.rglob("*.py")]
    return sorted(".".join(p.parts).removesuffix(".__init__") for p in files)


def family_names(words: set[str]) -> pr.Scrubber:
    """Each word is the family name of a player. "Jordan" is the player 1."""
    return scrubber("Jordan", *(f"Zed {w.capitalize()}" for w in sorted(words)))


@pytest.mark.parametrize("eol", LINE_ENDS)
def test_no_name_changes_a_word_of_the_format(eol: str) -> None:
    """A family name can be equal to each word of the formats and of the logger names: the word
    in small letters stays in the JSON files, in ``link.txt`` and in the log."""
    loggers = logger_names()
    words = words_of_the_formats() | set(SMALL_WORD.findall(" ".join(loggers)))
    assert {"impact", "major", "wall", "post", "press", "ring", "bridge", "storage"} <= words
    assert len(words) > 600
    s = family_names(words)
    lines = [
        # Not ERROR: a player Zed Error changes a word in capital letters.
        *(f"2026-12-24T10:00:00.123Z E MainThread {name}: x" for name in loggers),
        *(f"the {w} 3, {w}_time, x_{w}, {w}s, D:\\{w}.x, '{w}', --{w}={w}" for w in sorted(words)),
    ]
    log = "".join(line + eol for line in lines)
    assert s.file_text("flopshot.log", log) == log
    # Each word as a field name and as a value. Not the value of the field with its own name:
    # the values of some fields change always (``player``, ``serial``, ``key``).
    values = {
        w: {w: 1, f"{w}_us": 2, "name": f"{w}_time", "note": f"the {w}", "all": [w]} for w in words
    }
    data = {**values, "raw": {"text": log}}
    for text in (json.dumps(data), json.dumps(data, indent=1).replace("\n", eol)):
        assert s.file_text("shot.json", text) == text
    events = "".join(
        json.dumps({w: 1, "reason": w, "text": f"the {w}"}) + eol for w in sorted(words)
    )
    assert s.file_text("events.jsonl", events) == events
    link = "".join(f"@{json.dumps({'t': w, w: 1, 'text': w})}{eol}" for w in sorted(words))
    assert s.file_text("link.txt", link) == link
    # A test of the test: each of these names operates.
    stays = {w for w in words if s.text(w.capitalize()) == w.capitalize()}
    assert stays == words & pr._COMMON_NAMES
    assert all(s.text(w.upper()).startswith("player ") for w in words - stays)


def test_no_name_changes_a_word_of_a_simulated_session(tmp_path: Path, sim_setup: SimSetup) -> None:
    """The same for all the texts of a real session and its log: each word of these texts is the
    family name of a player."""
    run = applog.setup(tmp_path / "logs", "debug", console=False, hooks=False)
    try:
        app, events = start_app(tmp_path / "data", sim_setup)
        sim_setup.server.controller.test_ready()
        app.command(cmd.ManualTrigger())
        events.wait(out.RecordCompleted)
        app.end()
    finally:
        run.close()
    folder = session_folder(tmp_path / "data")
    files = [p for p in folder.rglob("*") if p.suffix in (".json", ".jsonl", ".txt")]
    found = {p.name: p.read_bytes().decode("utf-8") for p in [*files, run.path]}
    assert {"session.json", "events.jsonl", "shot.json", "labels.json", "link.txt"} < set(found)
    # Not the words of the radar data: they are not text.
    texts = [pr._DATA_FIELD.sub("", text) for text in found.values()]
    words = set(SMALL_WORD.findall("\n".join(texts).lower()))
    words -= {"jordan"} | set(SMALL_WORD.findall(str(tmp_path).lower()))
    assert {"strobe", "trigger", "clock", "camera", "flopshot"} <= words
    s, only_jordan = family_names(words), scrubber("Jordan")
    for name, original in found.items():
        for eol in ("\n", "\r\n"):
            # In small letters: a word at the start of a sentence can be a name.
            text = original.replace("\r\n", "\n").replace("\n", eol).lower()
            assert s.file_text(name, text) == only_jordan.file_text(name, text), name
            text = original.replace("\r\n", "\n").replace("\n", eol)
            clean, wanted = s.file_text(name, text), only_jordan.file_text(name, text)
            if name.endswith(".json"):
                assert field_names(json.loads(clean)) == field_names(json.loads(wanted)), name


def field_names(value: object) -> list[str]:
    if isinstance(value, dict):
        return [n for k, v in value.items() for n in (k, *field_names(v))]
    return [n for v in value for n in field_names(v)] if isinstance(value, list) else []


# ---------------------------------------------------------------- radar data, lines


def radar_samples(text: str) -> list[bytes]:
    records = [json.loads(line.lstrip("@")) for line in text.splitlines()]
    return [base64.b64decode(r[k], validate=True) for r in records if "fmt" in r for k in "qi"]


TWO_LETTERS = [a + b for a in string.ascii_uppercase for b in string.ascii_lowercase]


def test_a_name_does_not_change_the_radar_data(tmp_path: Path) -> None:
    text = simulated_link_text()
    s = scrubber(*TWO_LETTERS)
    clean = s.file_text("link.txt", text)
    assert len(radar_samples(text)) == 5 * 16 * 2
    assert radar_samples(clean) == radar_samples(text) and clean == text
    # A test of the test: without the protection, names are in the data.
    assert s._clean(text) != text
    # The names outside the data still change, in the same line too.
    line = next(x for x in text.splitlines() if '"q"' in x)
    assert s.text(f"Zv: {line} Zv") == f"player 672: {line} player 672"


def test_a_controller_line_in_another_file_keeps_its_data() -> None:
    line = next(x for x in simulated_link_text().splitlines() if '"q"' in x)
    record = json.loads(line.lstrip("@"))
    record |= {"q": "Zv//" * 9, "i": "//Zv" * 9}
    line = "@" + json.dumps(record, separators=(",", ":"))
    s = scrubber("Zv")
    for event in ({"type": "controller", "text": f"Zv {line}"}, {"record": record, "note": "Zv"}):
        text = json.dumps(event) + "\n"
        assert json.loads(s.json_lines(text)) == json.loads(
            text.replace('"Zv ', '"player 1 ').replace('"Zv"', '"player 1"')
        )
        assert s.text(f"INFO {event!r}").count("Zv") == 18


@pytest.mark.parametrize("char", ["\u2028", "\u2029", "\x85", "\x0b", "X"])
def test_only_a_line_feed_ends_a_line_of_json(char: str) -> None:
    event = json.dumps({"text": f"a{char} Jordan", "computer": "KIMS-PC"}, ensure_ascii=False)
    # A control character is not valid in JSON without its escape; the other ones are.
    lines = scrubber("Jordan").json_lines(f"{event}\r\n{event}\n{event}")
    wanted = json.dumps({"text": f"a{char} player 1", "computer": "computer"}, ensure_ascii=False)
    assert lines == f"{wanted}\r\n{wanted}\n{wanted}"


@pytest.mark.parametrize("eol", LINE_ENDS)
def test_the_radar_data_and_the_names_of_a_log_with_each_line_end(eol: str) -> None:
    line = next(x for x in simulated_link_text().splitlines() if '"q"' in x)
    s = scrubber(*TWO_LETTERS)
    text = f"Zv{eol}{line}{eol}{HOME}{eol}C:\\Users\\kim{eol}/home/kim{eol}alexs on BAY-7{eol}"
    assert s.text(text) == eol.join(
        ["player 672", line, "<home>", "<home>", "<home>", "<user> on computer", ""]
    )


@pytest.mark.parametrize("eol", LINE_ENDS)
def test_a_name_at_a_line_end_of_a_long_text(eol: str) -> None:
    """A long text is changed in blocks. A block ends at a line end."""
    text = f"Jordan{eol}" * 20_000
    assert len(text) > 4 * pr._BLOCK_CHARS
    assert scrubber("Jordan").text(text) == f"player 1{eol}" * 20_000


@pytest.mark.parametrize("eol", LINE_ENDS)
def test_a_secret_with_more_than_one_line(tmp_path: Path, eol: str) -> None:
    """For example a private key. The log file has the line end of the system in it."""
    secret = "-----BEGIN\nMIIabc\nEND-----"
    log = tmp_path / "flopshot-20261224T100000Z-p50.log"
    write_log(log, f"the key is {secret} here\n{secret!r}\n", eol)
    entry = pr.plan(options(None, settings={"private_key": secret}, log_files=[log]))[-1]
    assert pr.entry_bytes(entry).decode() == f"the key is <set> here{eol}'<set>'{eol}"


@pytest.mark.parametrize("eol", LINE_ENDS)
def test_a_damaged_json_text_with_a_secret_name_in_a_file_of_the_session(
    session: Path, tmp_path: Path, eol: str
) -> None:
    """The settings do not have this secret, thus only its name tells it."""
    events = [
        {"type": "error", "text": '{"backend": "x", "api_key": "sk-in-event'},
        {"type": "error", "text": '{"backend": "x", "api_key": "sk-in-event"}'},
        {"type": "error", "text": '{"backend": "x", "model": "Jordan'},
    ]
    path = session / names.EVENTS_JSONL
    path.write_bytes("".join(json.dumps(e) + eol for e in events).encode("utf-8"))
    found = read_zip(pr.write(pr.plan(options(session)), tmp_path / "r.zip"))
    text = found["session/events.jsonl"].decode()
    assert text.count(eol) == text.count("\n") == 3
    assert [json.loads(line)["text"] for line in text.splitlines()] == [
        "<set>",
        '{"backend": "x", "api_key": "<set>"}',
        '{"backend": "x", "model": "player 1',
    ]


# ---------------------------------------------------------------- the log at the save


def test_a_rotation_after_the_plan_loses_no_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(applog, "MAX_BYTES", 1500)
    run = applog.setup(tmp_path / "logs", console=False, hooks=False)
    try:
        log = logging.getLogger("q")
        log.error("THE FAULT")
        given = options(None, log_files=pr.select_log_files(run.log_dir, current=run.path))
        entries = pr.plan(given)
        for _ in range(12):
            log.error("later %s", "x" * 50)
        assert "THE FAULT" not in run.path.read_text("utf-8")
        logs = pr.select_log_files(run.log_dir, current=run.path)
        new = pr.with_new_logs(entries, given, logs)
        found = read_zip(pr.write(new, tmp_path / "r.zip"))
    finally:
        run.close()
    assert any(b"THE FAULT" in data for data in found.values())
    assert [n for n in found if n.startswith("logs/")] == [f"logs/{p.name}" for p in logs]
    assert [e["name"] for e in json.loads(found["report.json"])["entries"]] == list(found)[1:]


@pytest.mark.parametrize("eol", LINE_ENDS)
def test_new_logs_change_only_the_log_entries(session: Path, tmp_path: Path, eol: str) -> None:
    given = options(session, images=True)
    entries = pr.plan(given)
    log = tmp_path / "flopshot-20261224T100000Z-p50.log"
    write_log(log, "I flopshot.applog: settings: players = 'Kim'\nKim, Jordan\n", eol)
    new = pr.with_new_logs(entries, given, [log])
    assert [e for e in new[1:] if e.name != f"logs/{log.name}"] == entries[1:]
    assert [e.name for e in new[3:6]] == [
        "settings.json",
        f"logs/{log.name}",
        "session/session.json",
    ]
    text = read_zip(pr.write(new, tmp_path / "r.zip"))[f"logs/{log.name}"].decode()
    assert text.endswith(f"settings: players = player 3{eol}player 3, player 1{eol}")


@pytest.mark.parametrize("eol", LINE_ENDS)
@pytest.mark.parametrize(
    ("value", "stays"),
    [("SN987650", False), ("0001", True), ("\\\\?\\usb#vid_32e4#SN987650", True)],
)
def test_the_cameras_of_the_command_line_in_the_log(
    tmp_path: Path, value: str, stays: bool, eol: str
) -> None:
    header = {"options": {"camera_a": value, "camera_b": None}}
    run = applog.setup(tmp_path, console=False, hooks=False, header=header)
    logging.getLogger("q").error("no camera %s", value)
    run.close()
    write_log(run.path, run.path.read_text("utf-8"), eol)
    entry = pr.plan(options(None, log_files=[run.path]))[-1]
    text = pr.preview_text(entry)
    assert f"options: camera_a = camera a{eol}" in text
    assert f"options: camera_b = None{eol}" in text
    # A path or a short number changes only in the line of the option.
    assert ("no camera camera a" in text) is not stays


# ---------------------------------------------------------------- view, place, module


@pytest.mark.parametrize("eol", LINE_ENDS)
def test_the_view_of_a_long_log_has_complete_lines(tmp_path: Path, eol: str) -> None:
    log = tmp_path / "flopshot-20261224T100000Z-p50.log"
    write_log(log, "".join(f"{i} alexs\n" for i in range(5000)), eol)
    entry = pr.plan(options(None, log_files=[log]))[-1]
    for limit in range(1000, 1012):  # the cut is at each character of a line and of its end
        view = pr.preview_text(entry, limit)
        assert view.startswith(f"0 <user>{eol}") and view.endswith(f"4999 <user>{eol}")
        assert "not in this view" in view and "alexs" not in view and len(view) < 1300
        lines = [line for line in view.splitlines() if line and "not in this view" not in line]
        assert all(re.fullmatch(r"\d+ <user>", line) for line in lines)


def test_the_place_of_the_zip(session: Path) -> None:
    root = session.parent
    assert pr.target_problem(session / "records" / "r.zip", root)
    assert pr.target_problem(root / "r.zip", root) == ""
    assert pr.default_file_name(NOW) == "flopshot-report-20261224T103005Z.zip"


def test_the_module_has_no_network_no_qt_and_no_app_log() -> None:
    tree = ast.parse(Path(pr.__file__).read_text("utf-8"))
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            found |= {node.module or ""} | {f"{node.module}.{a.name}" for a in node.names}
    tops = {m.split(".")[0] for m in found}
    assert not tops & {"socket", "urllib", "http", "ssl", "ftplib", "smtplib", "requests"}
    assert not tops & {"PySide6", "subprocess", "asyncio"}
    assert not any(m.startswith(("flopshot.ui", "flopshot.applog")) for m in found)


def test_the_report_gives_no_log_line_with_a_name(
    session: Path, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.DEBUG):
        pr.write(pr.plan(options(session)), tmp_path / "r.zip")
    assert caplog.records == []
