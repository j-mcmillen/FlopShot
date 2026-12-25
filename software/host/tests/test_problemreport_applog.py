"""The problem report with a real log file of ``applog`` (issue #423, the join of the two parts).

The tests of ``problemreport`` use written examples of the log header. This test makes the log
file with ``applog.setup`` and reads the written zip.
"""

from __future__ import annotations

import logging
import zipfile
from pathlib import Path

import pytest

from flopshot import applog, problemreport


@pytest.mark.parametrize("eol", ["\n", "\r\n"], ids=["lf", "crlf"])
def test_the_report_removes_the_personal_data_of_a_real_log_file(tmp_path: Path, eol: str) -> None:
    """The log file has the line end of the system. The test gives it each of the two."""
    home = "C:\\Users\\alexander"
    settings = {
        "players": ["Mara Lindqvist", "Tom Okafor"],
        "player": "Mara Lindqvist",
        "location": "Hall 7 of the club",
        "data_root": home + "\\FlopShot\\data",
        "vlm": '{"backend": "x", "api_key": "S1-secret-text"}',
    }
    header = {"options": {"data_root": Path(home) / "FlopShot" / "data"}, "settings": settings}
    run = applog.setup(tmp_path / "logs", "info", console=False, header=header, hooks=False)
    try:
        logging.getLogger("flopshot.test").warning(
            "The player Mara Lindqvist started a session in %s\\FlopShot\\data", home
        )
    finally:
        run.close()
    run.path.write_bytes(run.path.read_text("utf-8").replace("\n", eol).encode("utf-8"))
    files = problemreport.select_log_files(tmp_path / "logs", current=run.path)
    assert run.path in files
    options = problemreport.ReportOptions(
        log_files=files,
        settings=settings,
        user_names=["alexander"],
        homes=[home],
        computers=["CAPTURE-PC-7"],
    )
    target = problemreport.write(problemreport.plan(options), tmp_path / "report.zip")
    with zipfile.ZipFile(target) as archive:
        names = archive.namelist()
        texts = {name: archive.read(name).decode("utf-8", "replace") for name in names}
    log_name = f"logs/{run.path.name}"
    assert log_name in names
    assert texts[log_name].count(eol) == texts[log_name].count("\n") > 10
    assert "player 1" in texts[log_name] and "<location>" in texts[log_name]
    for name, text in texts.items():
        for secret in ("alexander", "Lindqvist", "Okafor", "Hall 7", "S1-secret-text"):
            assert secret not in text, (name, secret)
