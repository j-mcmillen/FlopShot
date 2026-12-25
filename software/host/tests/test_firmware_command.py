"""The command flopshot-firmware-update and the esptool flasher (issue #195). esptool itself
is replaced by a fake runner that gives the output lines of esptool: no hardware, no port."""

from __future__ import annotations

import importlib.metadata
import signal
import sys
import tomllib
from collections.abc import Callable, Iterator, Sequence
from dataclasses import replace
from pathlib import Path

import pytest
from firmware_fakes import (
    ESPRESSIF_PORT,
    SilentTransport,
    SimFlasher,
    firmware_020_armed,
    identity_of,
)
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
from flopshot.sim import SimServer, controller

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
    assert f"Change: firmware {controller.FW_VERSION} to firmware 0.7.0." in lines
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


def test_inspect_tells_to_fit_the_safe_shunt(firmware: Path) -> None:
    code, lines = _run([str(firmware), "--inspect"])
    assert code == 0 and any("SAFE shunt (J10 pins 1-2)" in ln for ln in lines)


def test_a_recovery_shows_the_warning_before_the_question(firmware: Path) -> None:
    questions: list[str] = []
    lines: list[str] = []

    def ask(question: str) -> str:
        questions.append(question)
        lines.append("<question>")
        return "n"

    flasher = SimFlasher(None)
    port = SilentTransport()
    code = cli.run(
        cli.build_parser().parse_args([str(firmware), "--port", "COM5"]),
        flasher=flasher, interactive=True, ask=ask, out=lines.append,
        transport_factory=lambda: port, timing=replace(FAST, hello_s=1.0),
        port_identity=identity_of(ESPRESSIF_PORT),
    )  # fmt: skip
    assert code == 6 and flasher.writes == [] and questions
    warning = next(i for i, ln in enumerate(lines) if ln.startswith("WARNING:"))
    assert warning < lines.index("<question>")
    text = lines[warning]
    assert "cannot read the strobe state" in text and "takes the firmware off the pins" in text
    assert "SAFE shunt (J10 pins 1-2)" in text
    assert "stop" not in port.written


def test_the_command_refuses_an_old_firmware_without_a_hello(firmware: Path) -> None:
    flasher = SimFlasher(None)
    for extra in ([], ["--yes"]):
        port = firmware_020_armed()
        code, lines = _run(
            [str(firmware), "--port", "COM5", *extra], flasher=flasher, interactive=True,
            ask=lambda q: "y", transport_factory=lambda port=port: port,
            timing=replace(FAST, hello_s=1.0), port_identity=identity_of(ESPRESSIF_PORT),
        )  # fmt: skip
        assert code == 3 and "no hello record" in lines[-1]
        assert "stop" not in port.written
    assert flasher.writes == []


def test_ctrl_c_has_no_effect_during_the_write(firmware: Path, server: SimServer) -> None:
    """The command ignores SIGINT from the start of the write to its end, then restores the
    handler."""
    before = signal.getsignal(signal.SIGINT)
    during: list[object] = []

    class Watch(SimFlasher):
        def write(self, port, path, progress):  # noqa: ANN001, ANN201
            during.append(signal.getsignal(signal.SIGINT))
            return super().write(port, path, progress)

    code, lines = _run(
        [str(firmware), "--port", "COM5", "--yes"], flasher=Watch(server),
        transport_factory=lambda: TcpTransport("127.0.0.1", server.port), timing=FAST,
    )  # fmt: skip
    assert code == 0, lines
    assert during == [signal.SIG_IGN]
    assert signal.getsignal(signal.SIGINT) is before
    assert any("The write cannot be stopped" in ln for ln in lines)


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
        ({"reported_proto": 99}, 5),  # a protocol that no firmware has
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
    # esptool 6 can change the texts and the options that the flasher uses.
    assert "esptool>=5.0,<6" in data["project"]["dependencies"]


def test_the_command_is_installed() -> None:
    from importlib.metadata import entry_points

    scripts = {e.name: e.value for e in entry_points(group="console_scripts")}
    assert scripts.get("flopshot-firmware-update") == "flopshot.firmware.cli:main"


# --- The esptool flasher (fake runner) ------------------------------------------------------

#: The output of esptool 5.7 through a pipe (the lines of the esptool logger, as the probe of
#: the review of #197 gave them).
V5_GOOD = [
    "esptool v5.7.0",
    "Connected to ESP32-S3 on COM5:",
    "Chip type:          ESP32-S3 (QFN56) (revision v0.2)",
    "Features:           Wi-Fi, BT 5 (LE), Dual Core + LP Core, 240MHz",
    "Stub flasher running.",
    "Configuring flash size...",
    "Flash will be erased from 0x00000000 to 0x0006afff...",
    "Compressed 435424 bytes to 250000...",
    "Writing at 0x00010000 ======>                         23.0% 97.66kB/425.22kB [0s]",
    "Writing at 0x00030000 ====================>           68.9% 292.97kB/425.22kB [0s]",
    "Writing at 0x00040000 ============================== 100.0% 425.22kB/425.22kB [0s]",
    "Wrote 435424 bytes (250000 compressed) at 0x00000000 in 6.1 seconds.",
    "Hash of data verified.",
    "Hard resetting via RTS pin...",
]
FATAL = "ERROR: A fatal error occurred: "


def _runner(lines: list[str], code: int) -> Callable[[Sequence[str], Callable[[str], None]], int]:
    calls: list[list[str]] = []

    def run(args: Sequence[str], on_line: Callable[[str], None]) -> int:
        calls.append(list(args))
        for line in lines:
            on_line(line + "\n")
        return code

    run.calls = calls  # type: ignore[attr-defined]
    return run


def test_the_flasher_reads_the_progress_and_the_verification() -> None:
    runner = _runner(V5_GOOD, 0)
    progress: list[float] = []
    report = EsptoolFlasher(runner).write("COM5", Path("fw.bin"), progress.append)
    assert report.verified and report.chip == "ESP32-S3"
    assert progress == pytest.approx([0.23, 0.689, 1.0, 1.0])
    assert runner.calls == [esptool_arguments("COM5", Path("fw.bin"))]  # type: ignore[attr-defined]


def test_a_progress_function_that_raises_does_not_stop_the_write() -> None:
    def broken(fraction: float) -> None:
        raise RuntimeError("display fault")

    report = EsptoolFlasher(_runner(V5_GOOD, 0)).write("COM5", Path("fw.bin"), broken)
    assert report.verified and report.log == tuple(V5_GOOD)


def test_the_esptool_arguments() -> None:
    args = esptool_arguments("COM5", Path("x.bin"))
    assert args[:8] == [
        "--chip", "esp32s3", "--port", "COM5", "--before", "default-reset", "--after",
        "hard-reset",
    ]  # fmt: skip
    assert args[8] == "write-flash" and args[-2:] == ["0x0", "x.bin"]
    for option in ("--flash-mode", "--flash-freq", "--flash-size"):
        assert args[args.index(option) + 1] == "keep"


RESET = "Hard resetting via RTS pin..."


@pytest.mark.parametrize(
    ("lines", "kind", "connected", "started", "download_mode"),
    [
        (
            ["Connecting......", FATAL + "Could not open COM5, the port is busy or doesn't "
             "exist.", "(could not open port 'COM5': PermissionError(13, 'Access is denied.', "
             "None, 5))"],
            FlashFailure.PORT_BUSY, False, False, False,
        ),
        (
            ["Connecting..........", FATAL + "Failed to connect to ESP32-S3: No serial data "
             "received."],
            FlashFailure.NO_CHIP_ANSWER, False, False, None,
        ),
        (   # esptool 5.7 loader.py: the connect fails before the teardown: no reset
            ["Connecting....", FATAL + "This chip is ESP32, not ESP32-S3. Wrong chip argument?"],
            FlashFailure.WRONG_CHIP, True, False, True,
        ),
        (   # cmds.py write_flash: the teardown resets the chip before the error line
            V5_GOOD[:10] + [RESET, FATAL + "MD5 of file does not match data in flash!"],
            FlashFailure.VERIFY_FAILED, True, True, False,
        ),
        (
            V5_GOOD[:10] + [RESET, FATAL + "Write failed, the written flash region is empty."],
            FlashFailure.WRITE_EMPTY, True, True, False,
        ),
        (
            V5_GOOD[:6] + [RESET, FATAL + "File 'fw.bin' (length 5000000) at offset 0x00000000 "
                           "will not fit in 4194304 bytes of flash. Change the flash_size "
                           "argument or flashing address."],
            FlashFailure.TOO_LARGE, True, False, False,
        ),
        (   # the port is gone: the reset text comes, but the reset is not possible
            V5_GOOD[:9] + ["Lost connection, retrying...", RESET,
                           "A serial exception error occurred: ClearCommError failed "
                           "(PermissionError(13, 'The device does not recognize the command.'))"],
            FlashFailure.PORT_LOST, True, True, True,
        ),
        (["something new"], FlashFailure.OTHER, False, False, None),
    ],
)  # fmt: skip
def test_the_flasher_maps_the_failures(
    lines: list[str],
    kind: FlashFailure,
    connected: bool,
    started: bool,
    download_mode: bool | None,
) -> None:
    with pytest.raises(FlashError) as info:
        EsptoolFlasher(_runner(lines, 2)).write("COM5", Path("fw.bin"), lambda f: None)
    err = info.value
    assert (err.kind, err.connected, err.write_started) == (kind, connected, started)
    assert err.download_mode_likely is download_mode
    assert err.log == tuple(lines) and err.detail
    assert classify_failure(lines, connected=connected) is kind


#: Texts that come from Windows at run time, not from the source of esptool or pyserial.
WINDOWS_TEXTS = {
    "Access is denied",
    "PermissionError",
    "being used by another process",
    "does not recognize the command",
}


def _package_source(distribution: str, package: str) -> str:
    """The source text of an installed package. The folder comes from the metadata of the
    distribution, not from a search in ``sys.path``: the script ``pytest`` puts its own folder
    first in ``sys.path``, and on Linux that folder has a script ``esptool.py`` (issue #396)."""
    folder = Path(str(importlib.metadata.distribution(distribution).locate_file(package)))
    assert (folder / "__init__.py").is_file(), f"{distribution} has no package {package}"
    return "\n".join(p.read_text("utf-8", errors="replace") for p in folder.rglob("*.py"))


def test_each_output_text_is_in_the_source_of_esptool_or_pyserial() -> None:
    """The texts that the flasher looks for exist in esptool 5 and pyserial (no import of
    esptool: the files are read). A text that esptool no longer has is a dead text."""
    source = _package_source("esptool", "esptool") + _package_source("pyserial", "serial")
    texts = [t for _, needles in esptool_flasher._FAILURES for t in needles]
    texts += [*esptool_flasher._CONNECTED, *esptool_flasher._WRITE_STARTED]
    texts += [*esptool_flasher._VERIFIED, *esptool_flasher._RESET]
    dead = [t for t in texts if t not in source and t not in WINDOWS_TEXTS]
    assert dead == []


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


def _script(tmp_path: Path, text: str) -> list[str]:
    """The command prefix that runs a stand-in script in place of esptool."""
    script = tmp_path / "stand_in.py"
    script.write_text(text, "utf-8")
    return [sys.executable, "-I", "-u", "-X", "utf8", str(script)]


def test_the_esptool_process_runner_ends_and_gives_the_lines(tmp_path: Path) -> None:
    """The real runner with a stand-in script: the lines with CR and LF arrive one by one, and
    the exit code comes back."""
    command = _script(
        tmp_path,
        "import sys\nprint('Writing at 0x0... (50 %)', end='\\r')\nprint('done \\u2501')\n"
        "print('args', ' '.join(sys.argv[1:]))\nsys.exit(3)\n",
    )
    lines: list[str] = []
    code = esptool_flasher.run_esptool_process(
        ["--chip", "esp32s3"], lines.append, 30.0, command=command
    )
    assert code == 3
    assert [ln.strip() for ln in lines] == [
        "Writing at 0x0... (50 %)", "done \u2501", "args --chip esp32s3",
    ]  # fmt: skip


def _decoy(folder: Path) -> None:
    """A package named esptool that prints DECOY."""
    (folder / "esptool").mkdir()
    (folder / "esptool" / "__init__.py").write_text("", "utf-8")
    (folder / "esptool" / "__main__.py").write_text("print('DECOY')\n", "utf-8")


def test_the_runner_starts_the_esptool_of_the_environment_not_a_decoy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A package esptool in the current folder, in the working folder and on PYTHONPATH, and
    ESPTOOL_* variables: the runner starts the installed esptool (its offline command
    'version'; no port) with its own defaults."""
    for name in ("cwd", "work", "path"):
        (tmp_path / name).mkdir()
        _decoy(tmp_path / name)
    monkeypatch.chdir(tmp_path / "cwd")
    monkeypatch.setenv("PYTHONPATH", str(tmp_path / "path"))
    monkeypatch.setenv("ESPTOOL_PORT", "COM250")
    lines: list[str] = []
    code = esptool_flasher.run_esptool_process(
        ["version"], lines.append, 60.0, cwd=tmp_path / "work"
    )
    text = "".join(lines)
    assert code == 0, text
    assert "DECOY" not in text and esptool_flasher.EsptoolFlasher.version() in text
    assert esptool_flasher.esptool_command()[1] == "-I"


def test_the_esptool_environment_has_no_python_and_esptool_variables() -> None:
    base = {
        "PATH": "p", "SystemRoot": "C:\\Windows", "PYTHONPATH": "x", "PYTHONHOME": "y",
        "pythonstartup": "z", "ESPTOOL_PORT": "COM9", "Esptool_Cfgfile": "a.cfg",
        "ESPTOOL": "kept: not a prefix of an option",
    }  # fmt: skip
    assert esptool_flasher.esptool_environment(base) == {
        "PATH": "p", "SystemRoot": "C:\\Windows", "ESPTOOL": "kept: not a prefix of an option",
    }  # fmt: skip


@pytest.mark.parametrize("fault", [KeyboardInterrupt, RuntimeError])
def test_an_interrupt_in_the_parent_does_not_stop_the_write(
    tmp_path: Path, fault: type[BaseException]
) -> None:
    """The parent leaves its read loop at line 2: the runner reads on until the stand-in
    process ends normally, then raises the fault."""
    done = tmp_path / "finished.txt"
    command = _script(
        tmp_path,
        "import time, pathlib\n"
        "for i in range(8):\n    print(f'Writing at 0x{i:08x} {i * 12}.0%')\n    time.sleep(0.1)\n"
        f"pathlib.Path({str(done)!r}).write_text('done')\nprint('Hash of data verified.')\n",
    )
    seen: list[str] = []

    def on_line(line: str) -> None:
        seen.append(line)
        if len(seen) == 2:
            raise fault("stop")

    with pytest.raises(fault):
        esptool_flasher.run_esptool_process([], on_line, 30.0, command=command)
    assert done.read_text() == "done"  # the process ended by itself, after the fault
    assert len(seen) == 2


def test_a_packed_app_does_not_start_esptool(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    flasher = EsptoolFlasher()
    assert flasher.unavailable() == esptool_flasher.FROZEN_TEXT
    with pytest.raises(FlashError) as info:
        flasher.write("COM5", Path("fw.bin"), lambda f: None)
    assert info.value.kind is FlashFailure.NO_TOOL and "packed app" in info.value.text
