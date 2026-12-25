"""Runs the C code of the radar club detectors on I/Q samples, on the computer (issue #413).

The module compiles ``software/firmware/test/radar_replay.c`` with the detectors of
``software/firmware/main`` (``radar_dsp.c``, ``radar_detector.c`` and each ``radar_det_*.c``) and
starts the program for each input. The names of the detectors, their parameters and their
defaults come from the C code: this module knows no detector.

The program is in a cache folder of the user, not in the repository. The name of its folder is a
hash of the sources, of the compiler and of its options: a change of a source gives a new build.

- ``FLOPSHOT_RADAR_BENCH_CACHE``: another cache folder.
- ``CC``: the C compiler. Without it, the module uses the first of gcc, cc and clang.
"""

from __future__ import annotations

import hashlib
import json
import os
import shlex
import shutil
import struct
import subprocess
import sys
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from flopshot.radarbench.format import FS_HZ, check_samples

#: The folder ``software/firmware`` of the repository.
FIRMWARE = Path(__file__).resolve().parents[4] / "firmware"
CFLAGS = ("-std=gnu17", "-O2", "-Wall", "-Wextra", "-Werror")
#: No fused multiply-add, so that each computer gives the same values.
SAME_VALUES = ("-ffp-contract=off",)
COMPILERS = ("gcc", "cc", "clang")
CACHE_VARIABLE = "FLOPSHOT_RADAR_BENCH_CACHE"
RUN_TIMEOUT_S = 1800.0

_REQUEST_MAGIC = 0x51525346
_ANSWER_MAGIC = 0x41525346
_VERSION = 1
_FLAG_BLOCKS = 1
_HEAD = struct.Struct("<6I2d")
_BLOCK = np.dtype([("flags", "<u4"), ("value", "<f4"), ("freq_hz", "<f4"), ("aux", "<f4")])


class ReplayError(RuntimeError):
    """The C code of the detectors cannot be built or cannot run."""


class NoCompilerError(ReplayError):
    """The computer has no C compiler."""


class ParameterError(ValueError):
    """A detector or a parameter that does not exist, or a value out of its range."""


# ---------------------------------------------------------------- build


def find_compiler() -> list[str]:
    """The command of the C compiler: ``CC`` of the environment, else gcc, cc or clang."""
    text = os.environ.get("CC", "").strip()
    if text:
        # A Windows path has backslashes and can have spaces: first try the text as one program.
        try:
            command = [text] if shutil.which(text) else shlex.split(text, posix=os.name != "nt")
        except ValueError as exc:  # a quote that does not close
            raise NoCompilerError(f"the variable CC cannot be read: {text} ({exc})") from exc
        program = shutil.which(command[0])
        if program is None:
            raise NoCompilerError(f"the C compiler of the variable CC was not found: {text}")
        return [program, *command[1:]]
    for name in COMPILERS:
        program = shutil.which(name)
        if program is not None:
            return [program]
    raise NoCompilerError(
        "no C compiler was found (gcc, cc or clang). The bench compiles the C code of the "
        "detectors on this computer. Install gcc (on Windows: MinGW-w64), or set the variable CC."
    )


def cache_folder() -> Path:
    text = os.environ.get(CACHE_VARIABLE)
    if text:
        return Path(text)
    if sys.platform == "win32" and os.environ.get("LOCALAPPDATA"):
        return Path(os.environ["LOCALAPPDATA"]) / "FlopShot" / "radar-replay"
    base = os.environ.get("XDG_CACHE_HOME")
    return (Path(base) if base else Path.home() / ".cache") / "flopshot" / "radar-replay"


def c_sources(firmware: Path = FIRMWARE) -> list[Path]:
    """The C files of the program. A new ``main/radar_det_*.c`` is in the list by its name."""
    main = firmware / "main"
    files = [
        firmware / "test" / "radar_replay.c",
        main / "radar_dsp.c",
        main / "radar_detector.c",
        *sorted(main.glob("radar_det_*.c")),
    ]
    for path in files:
        if not path.is_file():
            raise ReplayError(
                f"the C source {path.name} was not found: the bench needs the folder "
                "software/firmware of the repository"
            )
    return files


def source_hash(firmware: Path = FIRMWARE) -> str:
    """SHA-256 of the C files and of all headers of ``main``. The line ends do not count."""
    digest = hashlib.sha256()
    for path in [*c_sources(firmware), *sorted((firmware / "main").glob("*.h"))]:
        text = path.read_bytes().replace(b"\r\n", b"\n")
        digest.update(f"{path.name}\0{len(text)}\0".encode())
        digest.update(text)
    return digest.hexdigest()


def _build_key(sources: str, compiler: Sequence[str], options: Sequence[str]) -> str:
    try:
        stat = Path(compiler[0]).stat()
        version = f"{stat.st_size} {stat.st_mtime_ns}"
    except OSError:
        version = ""
    text = json.dumps([sources, list(compiler), version, list(options)])
    return hashlib.sha256(text.encode()).hexdigest()[:24]


def build(firmware: Path = FIRMWARE, cache: Path | None = None) -> Path:
    """The path of the program. It compiles only if the cache does not have this build."""
    compiler = find_compiler()
    options = [*CFLAGS, *SAME_VALUES]
    key = _build_key(source_hash(firmware), compiler, options)
    folder = (cache_folder() if cache is None else Path(cache)) / key
    program = folder / ("radar_replay.exe" if os.name == "nt" else "radar_replay")
    if program.is_file():
        return program
    try:
        folder.mkdir(parents=True, exist_ok=True)
        work = tempfile.TemporaryDirectory(dir=folder, prefix="build-", ignore_cleanup_errors=True)
    except OSError as exc:
        raise ReplayError(f"the cache folder of the bench cannot be written: {exc}") from exc
    with work as name:
        # Another process can build at the same time: each one compiles in its own folder, and
        # the replace is one operation.
        new = Path(name) / program.name
        command = [*compiler, *options, f"-I{firmware / 'main'}"]
        command += [str(path) for path in c_sources(firmware)]
        command += ["-lm", "-o", str(new)]
        try:
            done = subprocess.run(command, capture_output=True, text=True, errors="replace")
        except OSError as exc:
            raise ReplayError(f"the C compiler cannot start: {exc}") from exc
        if done.returncode != 0 or not new.is_file():
            raise ReplayError(
                f"the C compiler gave an error (status {done.returncode}):\n{done.stderr.strip()}"
            )
        try:
            new.replace(program)
        except OSError as exc:  # Windows: the other process already runs its program
            if not program.is_file():
                raise ReplayError(f"the program cannot be put in the cache: {exc}") from exc
    return program


# ---------------------------------------------------------------- detectors and runs


@dataclass(frozen=True, slots=True)
class ExtraParameter:
    """One extra parameter of a detector, from its descriptor in C."""

    name: str
    unit: str
    help: str
    default: float
    min: float
    max: float


@dataclass(frozen=True, slots=True)
class Detector:
    """One detector of the list in C. ``warmup_blocks``: the blocks after a reset in which it cannot
    detect. The first possible detection is at the end of block ``warmup_blocks + blocks``."""

    index: int
    name: str
    aux_name: str
    state_size: int
    threshold: float
    blocks: int
    warmup_blocks: int
    extra: tuple[ExtraParameter, ...]

    def params(
        self,
        threshold: float | None = None,
        blocks: int | None = None,
        extra: Mapping[str, float] | None = None,
    ) -> Params:
        """The parameters: the defaults of the detector, with the given values in place."""
        given = dict(extra or {})
        unknown = sorted(set(given) - {x.name for x in self.extra})
        if unknown:
            known = ", ".join(x.name for x in self.extra) or "none"
            raise ParameterError(
                f"the detector {self.name} has no parameter {unknown[0]!r} "
                f"(its extra parameters: {known})"
            )
        thr = _f32(self.threshold if threshold is None else threshold)
        count = self.blocks if blocks is None else blocks
        if not np.isfinite(thr):
            raise ParameterError("the threshold must be a finite number")
        if not 1 <= count < 2**32:
            raise ParameterError(f"blocks must be 1 or more, not {count}")
        values = {}
        for x in self.extra:
            value = _f32(given.get(x.name, x.default))
            if not _f32(x.min) <= value <= _f32(x.max):
                raise ParameterError(
                    f"{self.name}: {x.name} must be {x.min:g} to {x.max:g}, not {value:g}"
                )
            values[x.name] = value
        return Params(thr, int(count), values)


def _f32(value: float) -> float:
    """The value of the C code: single precision."""
    return float(np.float32(value))


@dataclass(frozen=True, slots=True)
class Params:
    """The parameters of a run. ``extra`` has each extra parameter of the detector."""

    threshold: float
    blocks: int
    extra: Mapping[str, float] = field(default_factory=dict)

    def text(self) -> str:
        parts = [f"threshold {self.threshold:g}", f"blocks {self.blocks}"]
        return ", ".join(parts + [f"{name} {value:g}" for name, value in self.extra.items()])

    def to_json(self) -> dict[str, Any]:
        # The shortest text of the single-precision number: 0.1 and not 0.10000000149.
        extra = {name: float(str(np.float32(v))) for name, v in self.extra.items()}
        thr = float(str(np.float32(self.threshold)))
        return {"threshold": thr, "blocks": self.blocks, "extra": extra}


@dataclass(frozen=True, slots=True)
class Run:
    """One run: a detector with its parameters and the frame at which the first block starts."""

    detector: Detector
    params: Params
    phase: int = 0


@dataclass(frozen=True, slots=True)
class RunResult:
    """The result of one run.

    ``detection_us``: the time of each detection = the END of the block that completes it.
    ``detection_blocks``: the index of these blocks. In the firmware one detection disarms the
    detector: only the first one can start a shot. The arrays of the blocks are ``None`` if they
    were not asked for.
    """

    run: Run
    n_blocks: int
    detection_blocks: np.ndarray
    detection_us: np.ndarray
    block_end_us: np.ndarray | None = None
    detected: np.ndarray | None = None
    blanked: np.ndarray | None = None
    value: np.ndarray | None = None
    freq_hz: np.ndarray | None = None
    aux: np.ndarray | None = None

    @property
    def first_us(self) -> float | None:
        """The time of the first detection, or ``None``."""
        return float(self.detection_us[0]) if self.detection_us.size else None


class Replayer:
    """The compiled program with the list of its detectors. Threads can use one object."""

    def __init__(self, firmware: Path = FIRMWARE, cache: Path | None = None) -> None:
        self.program = build(firmware, cache)
        self.source_hash = source_hash(firmware)
        try:
            data = json.loads(self._start("list", b""))
        except ValueError as exc:
            raise ReplayError(f"the list of the detectors cannot be read: {exc}") from exc
        self.block_frames = int(data["block_frames"])
        self._extra_max = int(data["extra_max"])
        self.detectors = tuple(
            Detector(
                index=k,
                name=d["name"],
                aux_name=d["aux_name"],
                state_size=d["state_size"],
                threshold=d["threshold"],
                blocks=d["blocks"],
                warmup_blocks=d["warmup_blocks"],
                extra=tuple(ExtraParameter(**x) for x in d["extra"]),
            )
            for k, d in enumerate(data["detectors"])
        )

    def detector(self, name: str) -> Detector:
        for d in self.detectors:
            if d.name == name:
                return d
        known = ", ".join(d.name for d in self.detectors)
        raise ParameterError(f"no detector has the name {name!r} (the detectors: {known})")

    def run(
        self,
        samples: np.ndarray,
        runs: Sequence[Run],
        *,
        first_us: float = 0.0,
        blank_us: Sequence[tuple[float, float]] = (),
        fs: float = FS_HZ,
        per_block: bool = False,
    ) -> list[RunResult]:
        """The results of ``runs`` on (n, 2) int32 samples (column 0 = Q, column 1 = I)."""
        a = check_samples(samples)
        dtype = np.dtype(
            [
                ("detector", "<u4"),
                ("phase", "<u4"),
                ("blocks", "<u4"),
                ("threshold", "<f4"),
                ("extra", "<f4", (self._extra_max,)),
            ]
        )
        table = np.zeros(len(runs), dtype)
        for k, r in enumerate(runs):
            if not 0 <= r.phase < self.block_frames:
                raise ParameterError(f"the block phase must be 0 to {self.block_frames - 1}")
            extra = [r.params.extra[x.name] for x in r.detector.extra]
            extra += [0.0] * (self._extra_max - len(extra))
            table[k] = (r.detector.index, r.phase, r.params.blocks, r.params.threshold, extra)
        head = _HEAD.pack(
            _REQUEST_MAGIC,
            _VERSION,
            _FLAG_BLOCKS if per_block else 0,
            a.shape[0],
            len(blank_us),
            len(runs),
            first_us,
            fs,
        )
        blank = np.asarray(blank_us, dtype="<f8").reshape(-1, 2)
        request = b"".join((head, blank.tobytes(), table.tobytes(), a.astype("<i4").tobytes()))
        answer = self._start("run", request)
        return self._results(answer, runs, first_us, fs, per_block)

    def _start(self, command: str, data: bytes) -> bytes:
        try:
            done = subprocess.run(
                [str(self.program), command],
                input=data,
                capture_output=True,
                timeout=RUN_TIMEOUT_S,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ReplayError(f"the program of the detectors failed: {exc}") from exc
        if done.returncode != 0:
            text = done.stderr.decode("utf-8", "replace").strip()
            raise ReplayError(f"the program of the detectors failed ({done.returncode}): {text}")
        return done.stdout

    def _results(
        self,
        answer: bytes,
        runs: Sequence[Run],
        first_us: float,
        fs: float,
        per_block: bool,
    ) -> list[RunResult]:
        out = []
        try:
            magic, count = struct.unpack_from("<2I", answer, 0)
            if magic != _ANSWER_MAGIC or count != len(runs):
                raise ValueError("wrong head")
            pos = 8
            for run in runs:
                n_blocks, n_det = struct.unpack_from("<2I", answer, pos)
                pos += 8
                det = np.frombuffer(answer, "<u4", n_det, pos).astype(np.int64)
                pos += 4 * n_det

                def end_us(blocks: np.ndarray, phase: int = run.phase) -> np.ndarray:
                    return first_us + (phase + (blocks + 1) * self.block_frames) * 1e6 / fs

                result = RunResult(run, n_blocks, det, end_us(det))
                if per_block:
                    b = np.frombuffer(answer, _BLOCK, n_blocks, pos)
                    pos += _BLOCK.itemsize * n_blocks
                    result = RunResult(
                        run,
                        n_blocks,
                        det,
                        end_us(det),
                        block_end_us=end_us(np.arange(n_blocks)),
                        detected=(b["flags"] & 1) != 0,
                        blanked=(b["flags"] & 2) != 0,
                        value=b["value"].copy(),
                        freq_hz=b["freq_hz"].copy(),
                        aux=b["aux"].copy(),
                    )
                out.append(result)
            if pos != len(answer):
                raise ValueError("wrong length")
        except (ValueError, struct.error) as exc:
            raise ReplayError(f"the answer of the program cannot be read: {exc}") from exc
        return out


def block_phases(count: int, block_frames: int = 240) -> list[int]:
    """``count`` block phases with equal distances in one block: 4 gives 0, 60, 120, 180."""
    if not 1 <= count <= block_frames:
        raise ParameterError(f"the number of the block phases must be 1 to {block_frames}")
    return [k * block_frames // count for k in range(count)]
