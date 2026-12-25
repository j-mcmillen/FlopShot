"""``flopshot-synth sets`` with a session folder that is not in the index (issue #399).

A run that stops during a session leaves a session folder that ``sets.json`` does not have. The
next run must tell it and stop, and must not make a second folder. The session writer changes
the session name for the folder name (``0.50m`` becomes ``0-50m``, 40 characters at most, a
number at the end for a name that is used). Most tests make the folders by hand and stop before
a render; the tests with a render use one small shot.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from flopshot.storage.names import NAME_MAX, session_folder_name
from flopshot.storage.session import MAX_NAME_SUFFIX
from flopshot.synth import session as synth_session
from flopshot.synth.cli import main as synth_main
from flopshot.synth.sets import cli, jobs
from flopshot.synth.sets import plan as plans
from flopshot.synth.sets.build import INDEX_FILE, Job
from flopshot.synth.sets.profiles import PROFILES

START = datetime(2026, 12, 20, 19, 30, 5)
#: A set with one shot in one session at the size ``ci``.
ONE_SHOT = ["--size", "ci", "--set", "difficult-out", "--distance", "0.5", "--workers", "1"]


def _run(out: Path, *args: str) -> int:
    return synth_main(["sets", str(out), *args])


def _job(**kwargs: Any) -> Job:
    return jobs(size="ci", **kwargs)[0]


def _make(job: Job, out: Path, suffix: int = 1, start: datetime = START) -> Path:
    """An empty session folder of ``job``, with the name that the session writer gives."""
    folder = job.folder(out) / session_folder_name(start, job.name, suffix)
    folder.mkdir(parents=True)
    return folder


def _folders(out: Path) -> list[str]:
    """The session folders of all the sets."""
    return sorted(p.name for p in out.glob("*/*/*/*") if p.is_dir())


def _index(out: Path) -> dict[str, Any]:
    return json.loads((out / INDEX_FILE).read_text(encoding="utf-8"))


@pytest.fixture
def no_write(monkeypatch: pytest.MonkeyPatch) -> None:
    """The test fails if the command starts to write a session."""

    def fail(*_a: object, **_k: object) -> None:
        raise AssertionError("the command writes a session")

    monkeypatch.setattr(cli, "write_job", fail)


def _run_and_stop(out: Path, *args: str) -> None:
    """A run with Ctrl+C at the start of the first record: the writer leaves an open session."""

    def stop(*_a: object, **_k: object) -> None:
        raise KeyboardInterrupt

    with pytest.MonkeyPatch.context() as m:
        m.setattr(synth_session._Writer, "_write_record", stop)
        with pytest.raises(KeyboardInterrupt):
            _run(out, *args)


# ---------------------------------------------------------------- with the command


@pytest.mark.parametrize("index", ["no file", "no entry"])
def test_a_session_that_is_not_in_the_index_stops_the_next_run(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], index: str
) -> None:
    """The test of the issue: a complete session, its entry is removed from the index."""
    assert _run(tmp_path, *ONE_SHOT) == 0
    before = _folders(tmp_path)
    assert len(before) == 1
    path = tmp_path / INDEX_FILE
    text = path.read_text(encoding="utf-8")
    if index == "no file":
        path.unlink()
    else:
        path.write_text(json.dumps({**json.loads(text), "sessions": {}}), encoding="utf-8")
    capsys.readouterr()
    assert _run(tmp_path, *ONE_SHOT) == 1
    err = capsys.readouterr().err
    assert "is not in the index" in err and "Remove it, then start again" in err
    assert before[0] in err
    assert _folders(tmp_path) == before
    # The session is in the index again: the command has nothing to do.
    path.write_text(text, encoding="utf-8")
    assert _run(tmp_path, *ONE_SHOT) == 0
    assert _folders(tmp_path) == before


def test_a_run_that_stopped_during_a_session_stops_the_next_run(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """After the removal of the folder that the message names, the command makes the session."""
    _run_and_stop(tmp_path, *ONE_SHOT)
    (left,) = tmp_path.glob("*/*/*/*")
    assert json.loads((left / "session.json").read_text(encoding="utf-8"))["end_utc"] is None
    assert not (tmp_path / INDEX_FILE).exists()
    assert _run(tmp_path, *ONE_SHOT) == 1
    assert left.name in capsys.readouterr().err
    assert _folders(tmp_path) == [left.name]
    left.rename(tmp_path / "removed")
    assert _run(tmp_path, *ONE_SHOT) == 0
    assert _folders(tmp_path) == [left.name]


def test_a_stopped_run_after_the_removal_of_the_folder_stops_the_next_run(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The index has the session, a person removed its folder, and the run that makes it again
    stops: the old entry must not point to the folder with a part of the session."""
    assert _run(tmp_path, *ONE_SHOT) == 0
    (first,) = tmp_path.glob("*/*/*/*")
    first.rename(tmp_path / "removed")
    _run_and_stop(tmp_path, *ONE_SHOT)
    assert _folders(tmp_path) == [first.name]  # the same name: the start time is fixed
    assert _index(tmp_path)["sessions"] == {}
    capsys.readouterr()
    assert _run(tmp_path, *ONE_SHOT) == 1
    assert first.name in capsys.readouterr().err
    assert _folders(tmp_path) == [first.name]


def test_a_stopped_run_of_another_count_after_the_removal_stops_the_next_run(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The same, but the old entry has another key (another count, the same session name)."""
    other = [*ONE_SHOT, "--count", "2"]
    assert _run(tmp_path, *ONE_SHOT) == 0
    (first,) = tmp_path.glob("*/*/*/*")
    first.rename(tmp_path / "removed")
    _run_and_stop(tmp_path, *other)
    assert _index(tmp_path)["sessions"] == {}
    # No second folder, and the first size does not take the folder as its session.
    for args in (other, ONE_SHOT):
        capsys.readouterr()
        assert _run(tmp_path, *args) == 1
        assert first.name in capsys.readouterr().err
        assert _folders(tmp_path) == [first.name]


def test_only_the_dead_entries_of_the_session_are_removed(tmp_path: Path) -> None:
    """An entry whose folder is there, and the entry of another session, stay in the index."""
    job, other = jobs(size="ci", sets=["chips"], distances=[0.5, 0.6])
    there, dead, dead_other = (
        _make(job, tmp_path),
        _make(job, tmp_path, 2),
        _make(other, tmp_path),
    )
    dead.rmdir()
    dead_other.rmdir()
    entries = {
        key: {"folder": folder.relative_to(tmp_path).as_posix()}
        for key, folder in (("a", there), ("b", dead), ("c", dead_other))
    }
    path = tmp_path / INDEX_FILE
    path.write_text(json.dumps({"format": "x", "sessions": entries}), encoding="utf-8")
    cli._remove_dead_entries(job, tmp_path)
    kept = {k: entries[k] for k in ("a", "c")}
    assert _index(tmp_path) == {"format": "x", "sessions": kept}
    # Nothing to remove: the file is not written again.
    text = json.dumps({"sessions": kept})
    path.write_text(text, encoding="utf-8")
    cli._remove_dead_entries(job, tmp_path)
    assert path.read_text(encoding="utf-8") == text


@pytest.mark.usefixtures("no_write")
def test_a_run_that_writes_nothing_does_not_change_the_index(tmp_path: Path) -> None:
    """The sessions of the run are in the index; an entry with another key has the
    same session name and no folder on the disk."""
    job = _job(sets=["chips"], distances=[0.5])
    folder = _make(job, tmp_path).relative_to(tmp_path).as_posix()
    entries = {job.key: {"folder": folder}, "another key": {"folder": folder + "-2"}}
    text = json.dumps({"sessions": entries})
    (tmp_path / INDEX_FILE).write_text(text, encoding="utf-8")
    args = ["--size", "ci", "--set", "chips", "--distance", "0.5", "--workers", "1"]
    assert _run(tmp_path, *args) == 0
    assert (tmp_path / INDEX_FILE).read_text(encoding="utf-8") == text


def test_another_count_in_the_same_output_folder_does_not_stop_the_run(tmp_path: Path) -> None:
    """The sessions of another size or count have the same session name and data folder, but
    another key. The index has them, thus they are not sessions of a stopped run."""
    assert _run(tmp_path, *ONE_SHOT) == 0
    assert _run(tmp_path, *ONE_SHOT, "--scale", "0.2") == 0
    folders = _folders(tmp_path)
    assert len(folders) == 2 and folders[1] == folders[0] + "-2"
    assert len(_index(tmp_path)["sessions"]) == 2


@pytest.mark.parametrize("repeated", ["distance", "set"])
def test_a_job_that_is_given_two_times_is_written_one_time(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], repeated: str
) -> None:
    value = {"distance": "0.5", "set": "difficult-out"}[repeated]
    args = [a if a != value else f"{value},{value}" for a in ONE_SHOT]
    key = _job(sets=["difficult-out"], distances=[0.5]).key
    again = f"{key}: given more than one time in this command, used one time"
    assert _run(tmp_path, *args) == 0
    text = capsys.readouterr().out
    assert again in text and "in the index" not in text and "1 sessions written" in text
    assert len(_folders(tmp_path)) == 1
    # The session is in the index now: one line for each of the two facts.
    assert _run(tmp_path, *args) == 0
    text = capsys.readouterr().out
    assert again in text and f"{key}: in the index, not written again" in text


@pytest.mark.usefixtures("no_write")
@pytest.mark.parametrize(
    ("distances", "names"),
    [("0.5,0.501", ("0.5 m", "0.501 m")), ("0.6,0.504,0.7,0.503", ("0.504 m", "0.503 m"))],
)
def test_two_distances_with_the_same_key_are_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], distances: str, names: tuple[str, str]
) -> None:
    """The key has the distance with two decimals. The command stops before it writes."""
    out = tmp_path / "out"
    args = [a if a != "0.5" else distances for a in ONE_SHOT]
    assert _run(out, *args) == 2
    err = capsys.readouterr().err
    assert all(name in err for name in names) and "two decimals" in err
    assert not out.exists()


# ---------------------------------------------------------------- folders made by hand


@pytest.mark.usefixtures("no_write")
@pytest.mark.parametrize("suffix", [1, 2, 3, 12])
@pytest.mark.parametrize(
    ("set_name", "profile"),
    [
        ("difficult-out", "default"),
        ("difficult-out", "study"),
        ("difficult-out", "study-7"),
        ("spin-nominal", "measured-7"),
        # The longest session names: 41 characters, the folder name has a part of them.
        ("moved-background", "measured-7"),
    ],
)
def test_a_folder_with_a_number_at_the_end_is_found(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    set_name: str,
    profile: str,
    suffix: int,
) -> None:
    job = _job(sets=[set_name], profiles=[profile], distances=[0.7])
    folder = _make(job, tmp_path, suffix, datetime(2025, 1, 2, 3, 4, 5))
    args = ["--size", "ci", "--set", set_name, "--profile", profile, "--distance", "0.7"]
    assert _run(tmp_path, *args, "--workers", "1") == 1
    assert folder.name in capsys.readouterr().err
    assert _folders(tmp_path) == [folder.name]


def test_other_folders_and_files_are_not_found(tmp_path: Path) -> None:
    job = _job(sets=["chips"], distances=[0.5])
    root = job.folder(tmp_path)
    root.mkdir(parents=True)
    for name in (
        "2026-12-20_193005_x-chips-0-50m-study",
        "2026-12-20_193005_x-chips-0-50m-study-2",
        "2026-12-20_193005_chips-0-50m-study-x",
        "2026-12-20_193005_chips-0-50m-study-1",
        "2026-12-20_193005_chips-0-50m-study-02",
        "2026-12-20_193005_chips-0-50m-study-7-2",
        "2026-12-20_193005_chips-0-50m",
        "2026-12-20_193005_chips-0.50m-study",
        "2026-99-20_193005_chips-0-50m-study",
        "copy_chips-0-50m-study",
        "chips-0-50m-study",
        "notes",
    ):
        (root / name).mkdir()
    (root / "2026-12-20_193005_chips-0-50m-study").write_text("a file", encoding="utf-8")
    assert cli._existing(job, tmp_path) == []
    second = _make(job, tmp_path, 2)
    assert cli._existing(job, tmp_path) == [second]


def test_a_name_with_a_number_at_the_end_is_not_the_name_without_it() -> None:
    name = session_folder_name(START, "chips-0.50m-study-7")
    assert cli._is_folder_of(name, "chips-0.50m-study-7")
    assert cli._is_folder_of(name + "-2", "chips-0.50m-study-7")
    assert not cli._is_folder_of(name + "-2", "chips-0.50m-study")
    assert not cli._is_folder_of(session_folder_name(START, "chips-0.50m-study"), name[18:])


def test_each_session_of_a_moved_set_finds_only_its_folder(tmp_path: Path) -> None:
    """The moved sets have more than one session in one data folder."""
    todo = jobs(sets=["moved-background"], profiles=["measured-7"], distances=[0.7], size="full")
    assert len(todo) == 10 and len({j.folder(tmp_path) for j in todo}) == 1
    made = {j.key: [_make(j, tmp_path), _make(j, tmp_path, 2)] for j in todo}
    for job in todo:
        assert cli._existing(job, tmp_path) == sorted(made[job.key])


def test_a_folder_that_the_index_has_is_not_found(tmp_path: Path) -> None:
    job = _job(sets=["chips"], distances=[0.5])
    first, second = _make(job, tmp_path), _make(job, tmp_path, 2)
    entry = {"folder": first.relative_to(tmp_path).as_posix()}
    text = json.dumps({"sessions": {"full/another/key": entry}})
    (tmp_path / INDEX_FILE).write_text(text, encoding="utf-8")
    assert cli._existing(job, tmp_path) == [second]


def test_two_sessions_of_the_sets_never_get_the_same_folder_name(tmp_path: Path) -> None:
    """``_existing`` knows a session only by its folder name. Thus two sessions with the same
    data folder must have different names, also after the cut to 40 characters and with a number
    at the end. A new set, profile or label that breaks this makes this test fail."""
    data: dict[Path, set[str]] = {}
    for size in plans.SIZES:
        for job in jobs(sets=[*plans.SETS, *plans.SPIN_SETS], profiles=list(PROFILES), size=size):
            data.setdefault(job.folder(tmp_path), set()).add(job.name)
    longest = max((n for names in data.values() for n in names), key=len)
    assert len(longest) > NAME_MAX  # the limit is used by the names of today
    for names in data.values():
        used: dict[str, str] = {}
        suffixes = range(1, MAX_NAME_SUFFIX + 1) if len(names) > 1 else (1,)
        for name in names:
            for suffix in suffixes:
                folder = session_folder_name(START, name, suffix)
                assert used.setdefault(folder, name) == name
