"""The command ``flopshot-triage``: one HTML report that tells where the records of a session
fail (issue #420; ``software/docs/triage-report.md``).

    flopshot-triage SESSION [SESSION ...] [--output FILE] [--mic-distance-m M]
                    [--no-images | --failed-images-only] [--no-detect] [--max-width PX]
                    [--title TEXT] [--utc TIME]

``build_report`` joins the parts: ``records.triage_session`` for each folder,
``conditions.evaluate`` for each session, ``conditions.evaluate_set`` for more than one session,
and ``thumbs.record_thumbs`` for each record. ``html.report_html`` makes the page.

The command only reads the sessions. It takes no session lock, writes no file into a session
folder (an output file in a session folder is refused) and reads no ``truth.json``. It starts no
analysis: a record without an analysis result is shown as such. ``--output`` replaces only a
regular file: a folder or a device is refused before the work.

Exit status (the values of ``flopshot-compare``, but a record without a result is not an error:
the report shows it): 0 when the report is written (also when the summary cannot be written to
the standard output: the error output then tells it), 1 when it cannot be written, 2 for a bad
argument, 3 when a session cannot be read (then no file is written), 130 after Ctrl-C.
"""

from __future__ import annotations

import argparse
import contextlib
import logging
import os
import shlex
import sys
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path

from flopshot.analysis.cli import _OneLineFormatter
from flopshot.core.config import MIC_DISTANCE_M
from flopshot.dataset.comparison import _distance, _safe_output, _utc, session_folder_of
from flopshot.storage import names
from flopshot.storage.events import utc_now
from flopshot.storage.fileio import write_bytes_atomic
from flopshot.triage import model as m
from flopshot.triage.conditions import evaluate, evaluate_set
from flopshot.triage.html import DEFAULT_TITLE, report_html
from flopshot.triage.records import triage_session
from flopshot.triage.thumbs import record_thumbs

PROG = "flopshot-triage"
DEFAULT_OUTPUT = Path("triage.html")
DEFAULT_MAX_WIDTH = 320

EXIT_OK = 0
EXIT_NOT_WRITTEN = 1
EXIT_BAD_ARGUMENT = 2
EXIT_SESSION = 3
EXIT_INTERRUPTED = 130

#: The records that get small images (``build_report``).
IMAGES_ALL = "all"
IMAGES_FAILED = "failed"
IMAGES_NONE = "none"
IMAGES = (IMAGES_ALL, IMAGES_FAILED, IMAGES_NONE)

#: The summary names at most this many records of one step.
RECORDS_NAMED = 20

Progress = Callable[[str], None]


class TriageError(RuntimeError):
    """A session cannot be used (the reason is in the text)."""


# ---------------------------------------------------------------- the report


def _read(folder: Path, mic_distance_m: float | None) -> m.SessionTriage:
    if folder.name.endswith(names.PARTIAL_SUFFIX):
        raise TriageError(f"{folder}: a .partial folder is not a session")
    if not (folder / names.SESSION_JSON).is_file():
        raise TriageError(f"{folder}: not a session folder (no {names.SESSION_JSON})")
    try:
        return triage_session(folder, mic_distance_m=mic_distance_m)
    except (OSError, ValueError) as exc:  # FormatError is a ValueError
        raise TriageError(f"{folder}: cannot read the session: {exc}") from exc


def _thumbs(
    folder: Path,
    session: m.SessionTriage,
    *,
    images: str,
    detect: bool,
    max_width: int,
    say: Progress,
) -> dict[int, tuple[m.Thumb, ...]]:
    """The small images by record number. If two records have one number: of the first one."""
    wanted: dict[int, m.RecordTriage] = {}
    for r in session.records:
        if r.kind != names.SHOT:  # a missed-shot record has no images
            continue
        if images == IMAGES_ALL or (images == IMAGES_FAILED and not r.ok):
            wanted.setdefault(r.number, r)
    out: dict[int, tuple[m.Thumb, ...]] = {}
    for k, r in enumerate(wanted.values(), start=1):
        say(f"{session.folder}: images of record {r.number:04d} ({k} of {len(wanted)})")
        thumbs = record_thumbs(folder, r, max_width=max_width, detect=detect)
        if thumbs:
            out[r.number] = thumbs
    return out


def build_report(
    folders: Iterable[Path],
    *,
    mic_distance_m: float | None = None,
    images: str = IMAGES_ALL,
    detect: bool = True,
    max_width: int = DEFAULT_MAX_WIDTH,
    created_utc: str | None = None,
    command: str = "",
    progress: Progress | None = None,
) -> m.Report:
    """The report of the session ``folders``, in the sequence of the folder names.

    ``images``: one of ``IMAGES``: the records that get small images. ``detect`` false: the
    images without a new run of the detector. ``mic_distance_m``: see ``triage_session``.
    ``created_utc``: the time of the report (None: the computer time). ``progress`` gets a line
    before the images of each record. ``TriageError`` if a session cannot be read."""
    if images not in IMAGES:
        raise ValueError(f"unknown value {images!r}: give {', '.join(IMAGES)}")
    say = progress or (lambda _text: None)
    paths = sorted((Path(f).resolve() for f in folders), key=lambda p: p.name)
    # All the sessions first: a session that cannot be read then costs no detector run.
    sessions = [(path, _read(path, mic_distance_m)) for path in paths]
    reports = tuple(
        m.SessionReport(
            session=session,
            conditions=evaluate(session),
            thumbs=_thumbs(
                path, session, images=images, detect=detect, max_width=max_width, say=say
            ),
        )
        for path, session in sessions
    )
    return m.Report(
        sessions=reports,
        set_conditions=evaluate_set([s for _, s in sessions]) if len(sessions) > 1 else (),
        created_utc=created_utc or utc_now(),
        command=command,
    )


# ---------------------------------------------------------------- the summary


def _numbers(records: Sequence[m.RecordTriage]) -> str:
    text = ", ".join(str(r.number) for r in records[:RECORDS_NAMED])
    more = len(records) - RECORDS_NAMED
    return f"{text} and {more} more" if more > 0 else text


def _conditions_line(conditions: Sequence[m.Condition]) -> str:
    parts = []
    for state in m.STATES:
        ids = [c.id for c in conditions if c.state == state]
        parts.append(f"{len(ids)} {m.STATE_TEXT[state]}" + (f" ({', '.join(ids)})" if ids else ""))
    return "Conditions of stages 3, 4 and 5: " + "; ".join(parts) + "."


def summary_text(report: m.Report) -> str:
    """The short text for the terminal: the records by their first failed step, and the number of
    the conditions with each state."""
    lines = []
    for part in report.sessions:
        s = part.session
        shots = sum(r.kind == names.SHOT for r in s.records)
        mark = " (synthetic)" if s.synthetic else ""
        lines.append(
            f"Session {s.folder}{mark}: {len(s.records)} record(s): {shots} shot, "
            f"{len(s.records) - shots} missed."
        )
        rows = [
            (m.STEP_TITLES[step], [r for r in s.records if r.first_failed == step])
            for step in m.STEPS
        ]
        rows = [(f"first failed step {title}", found) for title, found in rows]
        open_records = [r for r in s.records if r.first_failed is None]
        rows.append(("all steps pass", [r for r in open_records if r.ok]))
        rows.append(("no step fails, but not all are known", [r for r in open_records if not r.ok]))
        lines += [f"  {len(r):4d}  {text}: record {_numbers(r)}" for text, r in rows if r]
        lines.append(f"  {_conditions_line(part.conditions)}")
        lines += [f"  Note: {note}" for note in s.notes]
    if report.set_conditions:
        lines.append(
            f"All {len(report.sessions)} sessions. {_conditions_line(report.set_conditions)}"
        )
    return "\n".join(lines)


# ---------------------------------------------------------------- the command


def _width(text: str) -> int:
    try:
        v = int(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"not a whole number: {text}") from exc
    if v < 1:
        raise argparse.ArgumentTypeError(f"give 1 pixel or more, not {text}")
    return v


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog=PROG,
        description="Make one HTML report of recorded sessions: the first failed step of each "
        "record, the causes, small images with the circles of the detector, and the conditions "
        "of stages 3, 4 and 5 of the critical path. It only reads the sessions: it writes "
        "nothing into a session and starts no analysis (give each session to flopshot-analyse "
        "first).",
    )
    p.add_argument("sessions", nargs="+", type=Path, help="one or more session folders")
    p.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        metavar="FILE",
        help="the HTML file, not in a session folder; an earlier file is replaced, but not a "
        f"folder or a device (./{DEFAULT_OUTPUT})",
    )
    p.add_argument(
        "--mic-distance-m",
        "--mic-distance",
        type=_distance,
        default=None,
        metavar="M",
        help="the distance from the ball to the microphone in metres, for the sound delay "
        f"(that of the session calibration of each record; without one {MIC_DISTANCE_M:g}, not "
        "measured, and the capture check keeps the distance of the recording)",
    )
    images = p.add_mutually_exclusive_group()
    images.add_argument(
        "--no-images", action="store_true", help="no small images (the fastest report)"
    )
    images.add_argument(
        "--failed-images-only",
        action="store_true",
        help="small images only for the records in which not all the steps pass. Without this "
        "option each shot record gets its images; the detector needs approximately 1 to 2 "
        "seconds for each record of full size",
    )
    p.add_argument(
        "--no-detect",
        action="store_true",
        help="do not start the detector for the small images: they show only the ball at rest "
        "of the analysis result",
    )
    p.add_argument(
        "--max-width",
        type=_width,
        default=DEFAULT_MAX_WIDTH,
        metavar="PX",
        help=f"the largest width of a small image in pixels ({DEFAULT_MAX_WIDTH})",
    )
    p.add_argument("--title", default=None, help=f"the title of the report ({DEFAULT_TITLE})")
    p.add_argument(
        "--utc",
        type=_utc,
        default=None,
        help="a fixed time for the report, ISO 8601, so that two runs give the same file (the "
        "computer time)",
    )
    return p


def command_text(args: argparse.Namespace, folders: Iterable[Path]) -> str:
    """The command line for the report: the folder names only, no path (also not of the output
    file: the same report in another place then has the same bytes)."""
    words = [PROG, *(f.name for f in folders)]
    if args.mic_distance_m is not None:
        words += ["--mic-distance-m", f"{args.mic_distance_m:g}"]
    for name in ("no_images", "failed_images_only", "no_detect"):
        if getattr(args, name):
            words.append("--" + name.replace("_", "-"))
    if args.max_width != DEFAULT_MAX_WIDTH:
        words += ["--max-width", str(args.max_width)]
    return shlex.join(words)


def _folders(given: Iterable[Path]) -> list[Path]:
    """The folders, each one time. ``ValueError`` if two different folders have one name."""
    out: list[Path] = []
    for folder in (g.resolve() for g in given):
        if folder in out:
            continue
        if any(folder.name == f.name for f in out):
            raise ValueError(
                f"two session folders have the name {folder.name}: the report cannot tell them "
                "apart"
            )
        out.append(folder)
    return sorted(out, key=lambda p: p.name)


def _fail(text: str, status: int) -> int:
    print(f"{PROG}: {text}", file=sys.stderr)
    return status


def _print_summary(text: str) -> None:
    """The summary on the standard output. If it cannot be written (a full disk, a closed pipe),
    the report exists: a message, no failure."""
    try:
        print(text, flush=True)
    except OSError as exc:
        with contextlib.suppress(OSError):
            print(
                f"{PROG}: the report is written, but not the summary on the standard output: "
                f"{exc.strerror or type(exc).__name__}",
                file=sys.stderr,
            )
        # Python writes the rest of the buffer again at its end: without this it fails again.
        with contextlib.suppress(OSError, ValueError, AttributeError):
            null = os.open(os.devnull, os.O_WRONLY)
            os.dup2(null, sys.stdout.fileno())
            os.close(null)


def _run(args: argparse.Namespace) -> int:
    inside = session_folder_of(args.output)
    if inside is not None:
        return _fail(
            f"--output {args.output} is in the session folder {inside.name}: give a file outside "
            "the sessions (the files of a session do not change)",
            EXIT_BAD_ARGUMENT,
        )
    if args.output.is_dir():
        return _fail(
            f"--output {args.output} is a folder: give the name of the HTML file",
            EXIT_BAD_ARGUMENT,
        )
    if args.output.exists() and not args.output.is_file():
        return _fail(
            f"--output {args.output} is not a regular file (for example a device): the command "
            "does not replace it",
            EXIT_BAD_ARGUMENT,
        )
    try:
        folders = _folders(args.sessions)
    except ValueError as exc:
        return _fail(str(exc), EXIT_BAD_ARGUMENT)
    images = (
        IMAGES_NONE if args.no_images else IMAGES_FAILED if args.failed_images_only else IMAGES_ALL
    )
    try:
        report = build_report(
            folders,
            mic_distance_m=args.mic_distance_m,
            images=images,
            detect=not args.no_detect,
            max_width=args.max_width,
            created_utc=args.utc,
            command=command_text(args, folders),
            progress=lambda line: print(line, file=sys.stderr, flush=True),
        )
    except TriageError as exc:
        return _fail(str(exc), EXIT_SESSION)
    try:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        data = report_html(report, title=args.title).encode("utf-8")
        write_bytes_atomic(args.output, data, budget_s=5.0)
    except OSError as exc:
        return _fail(f"the report cannot be written: {exc}", EXIT_NOT_WRITTEN)
    _print_summary(f"{summary_text(report)}\nReport: {args.output}")
    return EXIT_OK


def main(argv: Sequence[str] | None = None) -> int:
    _safe_output()
    try:
        args = build_parser().parse_args(argv)
    except SystemExit as exc:  # argparse: a bad argument (2) or --help (0)
        return exc.code if isinstance(exc.code, int) else EXIT_BAD_ARGUMENT
    # One line for each warning (a damaged record), without a traceback.
    handler = logging.StreamHandler(sys.stderr)
    handler.setLevel(logging.WARNING)
    handler.setFormatter(_OneLineFormatter(f"{PROG}: %(levelname)s: %(message)s"))
    root = logging.getLogger()
    root.addHandler(handler)
    try:
        return _run(args)
    except KeyboardInterrupt:
        return _fail("stopped (Ctrl-C). No report is written.", EXIT_INTERRUPTED)
    finally:
        root.removeHandler(handler)


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = [
    "DEFAULT_OUTPUT",
    "EXIT_BAD_ARGUMENT",
    "EXIT_NOT_WRITTEN",
    "EXIT_OK",
    "EXIT_SESSION",
    "IMAGES_ALL",
    "IMAGES_FAILED",
    "IMAGES_NONE",
    "TriageError",
    "build_parser",
    "build_report",
    "main",
    "summary_text",
]
