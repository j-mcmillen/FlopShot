"""The command flopshot-firmware-update and the esptool flasher (issue #195). esptool itself
is replaced by a fake runner that gives the output lines of esptool: no hardware, no port."""

from __future__ import annotations

import tomllib
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path

import pytest
from firmware_fakes import SimFlasher
from firmware_images import ImageSpec, merged_image
from test_core_safety import is_arm_command

from flopshot.firmware import cli, esptool_flasher
from flopshot.firmware.esptool_flasher import (
    EsptoolFlasher,
    OutputWatch,
    classify_failure,
    esptool_arguments,
)
from flopshot.firmware.flasher import FlashError, FlashFailure
from flopshot.firmware.update import UpdateTiming
from flopshot.link.transport import TcpTransport
from flopshot.sim import SimServer

HOST = Path(__file__).resolve().parents[1]
FAST = UpdateTiming(
    hello_s=3.0, hello_try_s=0.3, request_s=1.0, console_s=0.3, release_s=0.2,
    reconnect_s=5.0, reopen_s=0.1,
)  # fmt: skip


@pytest.fixture
def server() -> Iterator[SimServer]:
    s = SimServer(port=0, seed=3)
    s.start()
    yield s
    s.close()
    assert not [ln for ln in s.controller.lines_received if is_arm_command(ln)]


@pytest.fixture
def firmware(tmp_path: Path) -> Path:
    path = tmp_path / "flopshot-firmware-0.7.0-esp32s3.bin"
    path.write_bytes(merged_image(ImageSpec(version="0.7.0")))
    return path


def _run(argv: list[str], **kw: object) -> tuple[int, list[str]]:
    lines: list[str] = []
    code = cli.run(cli.build_parser().parse_args(argv), out=lines.append, **kw)  # type: ignore[arg-type]
    return code, lines


# --- The command ----------------------------------------------------------------------------


def test_inspect_prints_the_report_and_opens_no_port(firmware: Path) -> None:
    code, lines = _run([str(firmware), "--inspect"], flasher=None)
    assert code == 0
    text = "\n".join(lines)
    assert "Version         0.7.0" in text and "ESP32-S3" in text and "SHA-256" in text


def test_a_refused_file_gives_exit_code_3(tmp_path: Path) -> None:
    bad = tmp_path / "app.bin"
    bad.write_bytes(merged_image(ImageSpec(project="other")))
    code, lines = _run([str(bad), "--inspect"])
    assert code == 3 and lines[0].startswith("REFUSED:") and "not FlopShot" in lines[0]


def test_an_update_needs_a_port(firmware: Path) -> None:
    code, lines = _run([str(firmware)], flasher=SimFlasher(None))
    assert code == 3 and "--port" in lines[-1]


def test_without_a_console_the_update_needs_yes(firmware: Path) -> None:
    flasher = SimFlasher(None)
    code, lines = _run([str(firmware), "--port", "COM5"], flasher=flasher, interactive=False)
    assert code == 3 and "--yes" in lines[-1] and flasher.writes == []


def test_a_missing_esptool_gives_a_plain_text(firmware: Path) -> None:
    flasher = SimFlasher(None, missing="The program esptool is not installed.")
    code, lines = _run([str(firmware), "--port", "COM5", "--yes"], flasher=flasher)
    assert code == 3 and "esptool is not installed" in lines[-1]


def test_the_user_sees_the_change_and_can_say_no(firmware: Path, server: SimServer) -> None:
    flasher = SimFlasher(server)
    questions: list[str] = []

    def ask(question: str) -> str:
        questions.append(question)
        return "n"

    code, lines = _run(
        [str(firmware), "--port", "COM5"], flasher=flasher, interactive=True, ask=ask,
        transport_factory=lambda: TcpTransport("127.0.0.1", server.port), timing=FAST,
    )  # fmt: skip
    assert code == 6 and flasher.writes == []
    assert "Change: firmware 0.6.0-sim to firmware 0.7.0." in lines
    assert any("SIMULATED" in ln for ln in lines)
    assert questions and "0.7.0" in questions[0]
    assert "stop" not in " ".join(server.controller.lines_received)


def test_the_user_says_yes_and_the_firmware_is_updated(firmware: Path, server: SimServer) -> None:
    flasher = SimFlasher(server)
    code, lines = _run(
        [str(firmware), "--port", "COM5"], flasher=flasher, interactive=True,
        ask=lambda q: "yes", transport_factory=lambda: TcpTransport("127.0.0.1", server.port),
        timing=FAST,
    )  # fmt: skip
    assert code == 0, lines
    assert lines[-1].startswith("UPDATED (confirm)") and "0.7.0" in lines[-1]
    assert "  write 100 %" in lines
    assert len(flasher.writes) == 1


def test_the_command_refuses_an_armed_controller(firmware: Path, server: SimServer) -> None:
    server.controller.test_ready(300)
    flasher = SimFlasher(server)
    for extra in ([], ["--yes"]):
        code, lines = _run(
            [str(firmware), "--port", "COM5", *extra], flasher=flasher, interactive=True,
            ask=lambda q: "y", transport_factory=lambda: TcpTransport("127.0.0.1", server.port),
            timing=FAST,
        )  # fmt: skip
        assert code == 3 and "armed" in lines[-1]
    assert flasher.writes == [] and server.controller.armed


@pytest.mark.parametrize(
    ("flasher_args", "code"),
    [
        ({"fail": FlashError(FlashFailure.NO_CHIP_ANSWER, log=("a", "b"))}, 1),
        ({"reported_fw": "0.6.0"}, 4),
        ({"reported_proto": 5}, 5),
    ],
)
def test_each_outcome_has_its_exit_code(
    firmware: Path, server: SimServer, flasher_args: dict, code: int
) -> None:
    flasher = SimFlasher(server, **flasher_args)
    got, lines = _run(
        [str(firmware), "--port", "COM5", "--yes"], flasher=flasher,
        transport_factory=lambda: TcpTransport("127.0.0.1", server.port), timing=FAST,
    )  # fmt: skip
    assert got == code, lines
    names = {o.value.upper() for o in cli.Outcome}
    outcome = next(ln.split(" ")[0] for ln in lines if ln.split(" ")[0] in names)
    assert cli.EXIT_CODES[cli.Outcome(outcome.lower())] == code


def test_the_exit_codes_are_different_for_each_outcome() -> None:
    assert len(set(cli.EXIT_CODES.values())) == len(cli.EXIT_CODES) == len(cli.Outcome)
    assert 2 not in cli.EXIT_CODES.values()  # argparse


def test_the_command_is_declared_in_pyproject() -> None:
    data = tomllib.loads((HOST / "pyproject.toml").read_text(encoding="utf-8"))
    assert data["project"]["scripts"]["flopshot-firmware-update"] == "flopshot.firmware.cli:main"
    assert any(d.startswith("esptool>=5") for d in data["project"]["dependencies"])


def test_the_command_is_installed() -> None:
    from importlib.metadata import entry_points

    scripts = {e.name: e.value for e in entry_points(group="console_scripts")}
    assert scripts.get("flopshot-firmware-update") == "flopshot.firmware.cli:main"


# --- The esptool flasher (fake runner) ------------------------------------------------------

V5_GOOD = [
    "esptool v5.0.2",
    "Connected to ESP32-S3 on COM5:",
    "Chip type:          ESP32-S3 (QFN56) (revision v0.2)",
    "Features:           Wi-Fi, BT 5 (LE), Dual Core + LP Core, 240MHz",
    "Stub flasher running.",
    "Configuring flash size...",
    "Flash will be erased from 0x00000000 to 0x0006afff...",
    "Compressed 435424 bytes to 250000...",
    "Writing at 0x00000000 [                              ]   0.0% 0/250000 bytes...",
    "Writing at 0x00030000 [=============>                ]  45.5% 113750/250000 bytes...",
    "Writing at 0x0006a000 [==============================] 100.0% 250000/250000 bytes...",
    "Wrote 435424 bytes (250000 compressed) at 0x00000000 in 6.1 seconds.",
    "Hash of data verified.",
    "Hard resetting via RTS pin...",
]
V4_GOOD = [
    "esptool.py v4.8.1",
    "Serial port COM5",
    "Connecting...",
    "Chip is ESP32-S3 (QFN56) (revision v0.2)",
    "Uploading stub...",
    "Running stub...",
    "Writing at 0x00010000... (12 %)",
    "Writing at 0x00060000... (100 %)",
    "Hash of data verified.",
    "Hard resetting via RTS pin...",
]


def _runner(lines: list[str], code: int) -> Callable[[Sequence[str], Callable[[str], None]], int]:
    calls: list[list[str]] = []

    def run(args: Sequence[str], on_line: Callable[[str], None]) -> int:
        calls.append(list(args))
        for line in lines:
            on_line(line + "\n")
        return code

    run.calls = calls  # type: ignore[attr-defined]
    return run


@pytest.mark.parametrize("output", [V5_GOOD, V4_GOOD])
def test_the_flasher_reads_the_progress_and_the_verification(output: list[str]) -> None:
    runner = _runner(output, 0)
    progress: list[float] = []
    report = EsptoolFlasher(runner).write("COM5", Path("fw.bin"), progress.append)
    assert report.verified and report.chip == "ESP32-S3"
    assert progress[-1] == 1.0 and progress == sorted(progress) and len(progress) >= 3
    assert runner.calls == [esptool_arguments("COM5", Path("fw.bin"))]  # type: ignore[attr-defined]


def test_the_esptool_arguments() -> None:
    args = esptool_arguments("COM5", Path("x.bin"))
    assert args[:8] == [
        "--chip", "esp32s3", "--port", "COM5", "--before", "default-reset", "--after",
        "hard-reset",
    ]  # fmt: skip
    assert args[8] == "write-flash" and args[-2:] == ["0x0", "x.bin"]
    for option in ("--flash-mode", "--flash-freq", "--flash-size"):
        assert args[args.index(option) + 1] == "keep"


@pytest.mark.parametrize(
    ("lines", "kind", "connected", "started"),
    [
        (
            ["Connecting......", "A fatal error occurred: Could not open COM5, the port is busy "
             "or doesn't exist.", "(could not open port 'COM5': PermissionError(13, 'Access is "
             "denied.', None, 5))"],
            FlashFailure.PORT_BUSY, False, False,
        ),
        (
            ["Connecting..........", "A fatal error occurred: Failed to connect to ESP32-S3: "
             "No serial data received."],
            FlashFailure.NO_CHIP_ANSWER, False, False,
        ),
        (
            ["Connecting....", "A fatal error occurred: This chip is ESP32 not ESP32-S3. Wrong "
             "--chip argument?"],
            FlashFailure.WRONG_CHIP, True, False,
        ),
        (
            V5_GOOD[:10] + ["A fatal error occurred: MD5 of file does not match data in flash!"],
            FlashFailure.VERIFY_FAILED, True, True,
        ),
        (
            V4_GOOD[:7] + ["A serial exception error occurred: ClearCommError failed "
                           "(PermissionError(13, 'The device does not recognize the command.'))"],
            FlashFailure.PORT_LOST, True, True,
        ),
        (["something new"], FlashFailure.OTHER, False, False),
    ],
)  # fmt: skip
def test_the_flasher_maps_the_failures(
    lines: list[str], kind: FlashFailure, connected: bool, started: bool
) -> None:
    with pytest.raises(FlashError) as info:
        EsptoolFlasher(_runner(lines, 2)).write("COM5", Path("fw.bin"), lambda f: None)
    err = info.value
    assert (err.kind, err.connected, err.write_started) == (kind, connected, started)
    assert err.log == tuple(lines) and err.detail
    assert classify_failure(lines, connected=connected) is kind


def test_a_missing_esptool_is_found_without_an_import(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(esptool_flasher.importlib.util, "find_spec", lambda name: None)
    flasher = EsptoolFlasher()
    assert "esptool is not installed" in (flasher.unavailable() or "")
    with pytest.raises(FlashError) as info:
        flasher.write("COM5", Path("fw.bin"), lambda f: None)
    assert info.value.kind is FlashFailure.NO_TOOL


def test_the_output_watch_splits_carriage_returns() -> None:
    seen: list[float] = []
    watch = OutputWatch(seen.append)
    for part in ["Writing at 0x00010000... (50 %)", "Writing at 0x00020000... (75 %)"]:
        watch.line(part)
    assert seen == [0.5, 0.75] and watch.write_started and watch.connected


def test_the_esptool_process_runner_ends_and_gives_the_lines(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The real runner with a stand-in module named esptool (a script on PYTHONPATH): the
    lines with CR and LF arrive one by one, and the exit code comes back."""
    import os

    fake = tmp_path / "esptool"
    fake.mkdir()
    (fake / "__init__.py").write_text("", "utf-8")
    (fake / "__main__.py").write_text(
        "import sys\nprint('Writing at 0x0... (50 %)', end='\\r')\nprint('done')\n"
        "print('args', ' '.join(sys.argv[1:]))\nsys.exit(3)\n",
        "utf-8",
    )
    monkeypatch.setenv("PYTHONPATH", str(tmp_path) + os.pathsep + os.environ.get("PYTHONPATH", ""))
    lines: list[str] = []
    code = esptool_flasher.run_esptool_process(["--chip", "esp32s3"], lines.append, 30.0)
    assert code == 3
    assert [ln.strip() for ln in lines] == [
        "Writing at 0x0... (50 %)", "done", "args --chip esp32s3",
    ]  # fmt: skip
