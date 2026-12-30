"""Batch run of the VLM labeller on the selected records (task V10-T2, issue #112).

The VLM labeller (``flopshot.vlm``, task V10-T1) labels one frame. This module runs it on each
frame of a list of shot records and writes each result as image labels with the source
``"vlm"`` (shot record format section 5.9.4). It has no Qt. The labelling view runs it in the
file worker of the shot browser (``ui/label_panel.py``), as the finder labels
(``finder_labels.py``).

Rules:

- The function is off by default (``VlmSettings.enabled`` False). Each frame goes out of the
  computer to the service of the backend. Thus the user interface shows ``consent_text`` and
  the user must confirm before each run.
- The settings (backend, model, timeout, on or off) are in the preference store of the app,
  key ``"vlm"`` (``load_settings``, ``save_settings``). They never contain an API key: the
  keys stay in the environment (vision plan, Vision 10).
- For each frame: ``labeller.label`` (it can take a long time; no session lock is held), then
  the file is read again, ``to_command`` makes the command (``examine`` with the source
  ``"vlm"``), and ``AnnotationEditor.submit`` writes it. The editor takes the session lock
  for this one write only (format section 5.9.9).
- A frame is skipped if it has a current examination of the source ``"vlm"`` with the same
  model and the same prompt version (``prompt_version``) for each requested kind. The model
  is the ``source_version`` of the items: the name that the service gives, which can be
  different from the model name of the settings (for example ``sonnet`` gives
  ``claude-sonnet-5-5``). Thus the skip uses the model name of the settings, the names that
  the service gave in this run, and the names that it gave in earlier runs with the same
  backend and model (``known``; the app keeps them in the preference store, key
  ``"vlm_served_names"``, ``load_served_names`` and ``save_served_names``).
- A failed frame (an error of the service, an answer that is not usable, a refused write) is
  counted, and the run continues with the next frame. After ``MAX_FAILURES_IN_ROW`` failed
  frames in a row, the run stops: the service or the setup is possibly not available.
- ``LabellerUnavailable`` (a missing package, tool or key) stops the run at once.
- Stop: the run stops before the next frame. A call to the model that runs is not
  interrupted; the timeout of the settings limits it.
"""

from __future__ import annotations

import json
import logging
import math
import threading
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Protocol

from flopshot.storage import annotations as store
from flopshot.storage.annotations import Annotations, NewBall, NewClub, NewTag
from flopshot.storage.events import utc_now
from flopshot.storage.reader import frame_file_problem, read_shot
from flopshot.vlm.factory import BACKENDS, DEFAULT_TIMEOUT_S, VlmSettings
from flopshot.vlm.interface import (
    KINDS,
    Kind,
    Labeller,
    LabellerError,
    LabellerUnavailable,
    LabelRequest,
    error_text,
    scrub,
    to_command,
)
from flopshot.vlm.prompt import PROMPT_VERSION

log = logging.getLogger(__name__)

SOURCE = "vlm"
#: The key of the VLM settings in the preference store (QSettings) of the app.
STORE_KEY = "vlm"
#: The run stops after this number of failed frames in a row (first value).
MAX_FAILURES_IN_ROW = 5
#: The limits of the timeout in the settings (seconds).
MIN_TIMEOUT_S = 5.0
MAX_TIMEOUT_S = 900.0
#: The number of failure texts that an outcome keeps.
KEPT_FAILURES = 20

#: A short name of the service of each backend, for the text of the confirmation.
SERVICES: dict[str, str] = {
    "claude_api": "the Anthropic API (Claude)",
    "gemini_api": "the Google Gemini API",
    "claude_cli": "Anthropic, through the command line tool Claude Code",
    "gemini_cli": "Google, through the Gemini CLI",
}

FrameKey = tuple[str, int]


# ---------------------------------------------------------------- settings


class Store(Protocol):
    """The part of ``QSettings`` that this module uses."""

    def value(self, key: str) -> Any: ...

    def setValue(self, key: str, value: Any) -> None: ...  # noqa: N802 (Qt name)

    def sync(self) -> None: ...


def settings_to_text(settings: VlmSettings) -> str:
    """The stored text of the settings. It has no key field (the keys stay in the
    environment)."""
    return json.dumps(
        {
            "enabled": bool(settings.enabled),
            "backend": settings.backend,
            "model": settings.model,
            "timeout_s": float(settings.timeout_s),
        }
    )


def settings_from_text(text: Any) -> VlmSettings:
    """The settings of ``settings_to_text``. A bad or missing value gives its default. A
    stored field with a name like ``api_key`` is ignored (it is never used)."""
    out = VlmSettings()
    if not isinstance(text, str) or not text.strip():
        return out
    try:
        raw = json.loads(text)
    except ValueError:
        log.warning("the stored VLM settings are damaged: the defaults are used")
        return out
    if not isinstance(raw, Mapping):
        return out
    changes: dict[str, Any] = {}
    if isinstance(raw.get("enabled"), bool):
        changes["enabled"] = raw["enabled"]
    if raw.get("backend") in BACKENDS:
        changes["backend"] = raw["backend"]
    model = raw.get("model")
    if isinstance(model, str) and model.strip():
        changes["model"] = model.strip()
    timeout = raw.get("timeout_s")
    if isinstance(timeout, int | float) and not isinstance(timeout, bool):
        changes["timeout_s"] = clamp_timeout(float(timeout))
    return replace(out, **changes)


def clamp_timeout(value: float) -> float:
    if not math.isfinite(value):
        return DEFAULT_TIMEOUT_S
    return min(MAX_TIMEOUT_S, max(MIN_TIMEOUT_S, value))


def load_settings(store_: Store | None) -> VlmSettings:
    if store_ is None:
        return VlmSettings()
    return settings_from_text(store_.value(STORE_KEY))


def save_settings(store_: Store | None, settings: VlmSettings) -> None:
    if store_ is None:
        return
    store_.setValue(STORE_KEY, settings_to_text(settings))
    store_.sync()


SERVED_KEY = "vlm_served_names"
#: The maximum number of served names that the store keeps for one backend and model.
MAX_SERVED_NAMES = 10


def _served_key(settings: VlmSettings) -> str:
    return f"{settings.backend}/{model_name(settings)}"


def _served_table(store_: Store | None) -> dict[str, list[str]]:
    if store_ is None:
        return {}
    text = store_.value(SERVED_KEY)
    try:
        raw = json.loads(text) if isinstance(text, str) and text.strip() else {}
    except ValueError:
        return {}
    if not isinstance(raw, Mapping):
        return {}
    return {
        str(k): [str(n) for n in v if isinstance(n, str)][:MAX_SERVED_NAMES]
        for k, v in raw.items()
        if isinstance(v, list)
    }


def load_served_names(store_: Store | None, settings: VlmSettings) -> list[str]:
    """The model names that the service gave in earlier runs with this backend and model."""
    return _served_table(store_).get(_served_key(settings), [])


def save_served_names(store_: Store | None, settings: VlmSettings, served: Iterable[str]) -> None:
    if store_ is None:
        return
    table = _served_table(store_)
    key = _served_key(settings)
    names = list(dict.fromkeys([*table.get(key, []), *(str(n) for n in served if n)]))
    table[key] = names[-MAX_SERVED_NAMES:]
    store_.setValue(SERVED_KEY, json.dumps(table))
    store_.sync()


def model_name(settings: VlmSettings) -> str:
    """The model of the settings, or the default model of the backend."""
    if settings.model:
        return settings.model
    from flopshot.vlm.factory import default_model

    try:
        return default_model(settings.backend)
    except LabellerUnavailable:
        return "(default model)"


def consent_text(settings: VlmSettings, records: int) -> str:
    """The message before a run: the images go out of the computer (vision plan, Vision 10)."""
    service = SERVICES.get(settings.backend, settings.backend)
    return (
        f"The VLM labeller sends each frame image of the {records} selected records out of "
        f"this computer to {service} (backend '{settings.backend}', model "
        f"'{model_name(settings)}'). The service receives the images and can keep them under "
        "the terms of your account. Do not continue if the images must stay on this computer. "
        "The labels come back as image labels with the source 'vlm'; a person must examine "
        "them. API keys come only from the environment; this app does not store them."
    )


# ---------------------------------------------------------------- the frames of a record


@dataclass(frozen=True)
class FrameTask:
    camera: str
    frame: int
    image: Path | None  # None: the frame has no image file
    width: int
    height: int
    #: Not empty: the frame file name of shot.json is refused (not a plain file name in the
    #: record folder). The frame is counted as failed with this reason.
    problem: str = ""
    rotation: int = 0  # the turn that the file needs (``file_rotation``)

    @property
    def key(self) -> FrameKey:
        return (self.camera, self.frame)


def record_frames(
    record_dir: Path, record: Any, frames: Iterable[FrameKey] | None = None
) -> list[FrameTask]:
    """The frames of a shot record (``read_shot`` without images), in the order of the
    cameras and of the frames. ``frames``: only these. None: all the frames, but of a stream
    window only the frames with a flash (the dark frames would only cost money)."""
    wanted = None if frames is None else set(frames)
    problems = getattr(record, "frame_problems", None) or {}
    out: list[FrameTask] = []
    for camera, data in sorted(record.cameras.items()):
        for f in data.frames if wanted is not None else data.frames_to_examine():
            if wanted is not None and (camera, f.frame) not in wanted:
                continue
            # The same check as the reader: a name out of the record folder is never opened.
            problem = problems.get((camera, f.frame), "")
            if not problem and f.file is not None:
                problem = frame_file_problem(Path(record_dir), f.file)
            path = None if f.file is None or problem else Path(record_dir) / f.file
            if path is not None and not path.is_file():
                path = None
            size = (int(f.width or 0), int(f.height or 0))
            out.append(FrameTask(camera, int(f.frame), path, *size, problem, f.file_rotation))
    return out


def examined_by(
    annotations: Annotations,
    camera: str,
    frame: int,
    models: Iterable[str],
    prompt_version: str = PROMPT_VERSION,
    kinds: Sequence[str] = KINDS,
) -> bool:
    """True if the frame has a current examination of the source "vlm" with one of these
    models and this prompt version, for each kind of ``kinds``."""
    models = set(models)
    done: dict[str, set[str]] = {}
    for exam in annotations.current_items(
        camera=camera, frame=frame, type="examination", source=SOURCE
    ):
        if exam.prompt_version == prompt_version and exam.source_version in models:
            done.setdefault(str(exam.source_version), set()).add(str(exam.kind))
    return any(found >= set(kinds) for found in done.values())


# ---------------------------------------------------------------- the run


@dataclass
class RecordOutcome:
    """The result of the VLM run for one record."""

    folder: Path
    number: int
    examined: int = 0  # frames written
    skipped: int = 0  # frames that the same model and prompt version examined before
    no_image: int = 0
    failed: int = 0
    balls: int = 0
    clubs: int = 0
    tags: int = 0
    rejected: int = 0  # items of the answers that the parser refused
    error: str = ""  # the record was not read
    submitted: bool = False  # the core writes it (the running session)

    @property
    def text(self) -> str:
        if self.error:
            return f"#{self.number:04d}: {self.error}"
        parts = [f"{self.examined} frames labelled"]
        if self.skipped:
            parts.append(f"{self.skipped} done before")
        if self.failed:
            parts.append(f"{self.failed} failed")
        if self.no_image:
            parts.append(f"{self.no_image} without image")
        parts.append(f"{self.balls} balls, {self.clubs} clubs, {self.tags} tags")
        return f"#{self.number:04d}: " + ", ".join(parts)


@dataclass
class BatchOutcome:
    model: str = ""
    records: list[RecordOutcome] = field(default_factory=list)
    failures: list[str] = field(default_factory=list)  # the first texts, without a key
    stopped: bool = False  # the user stopped the run
    aborted: str = ""  # the run stopped because of an error (the reason)
    total_frames: int = 0
    done_frames: int = 0  # frames that the run finished (written, skipped, failed)
    served: set[str] = field(default_factory=set)  # the model names that the service gave

    @property
    def examined(self) -> int:
        return sum(r.examined for r in self.records)

    @property
    def failed(self) -> int:
        return sum(r.failed for r in self.records)

    @property
    def skipped(self) -> int:
        return sum(r.skipped for r in self.records)

    @property
    def text(self) -> str:
        text = f"VLM labels ({self.model}): {self.examined} frames in {len(self.records)} records"
        if self.skipped:
            text += f", {self.skipped} done before"
        if self.failed:
            text += f", {self.failed} failed"
        text += "."
        if self.stopped:
            text += " Stopped."
        if self.aborted:
            text += f" The run stopped: {self.aborted}"
        errors = [r for r in self.records if r.error]
        if errors:
            text += f" {len(errors)} records not done: " + "; ".join(r.text for r in errors[:3])
        if self.failures and not self.aborted:
            text += f" First failure: {self.failures[0]}"
        return text


Progress = Callable[[int, int, str, "RecordOutcome"], None]


class _Run:
    """The state of one batch run (worker thread)."""

    def __init__(
        self,
        editor: Any,
        labeller: Labeller,
        kinds: tuple[Kind, ...],
        again: bool,
        stop: threading.Event | None,
        progress: Progress | None,
        known: Iterable[str] = (),
    ) -> None:
        self.editor = editor
        self.labeller = labeller
        self.kinds = kinds
        self.again = again
        self.stop = stop
        self.progress = progress
        self.models: set[str] = {str(labeller.model), *known}
        self.in_row = 0
        self.batch = BatchOutcome(model=str(labeller.model))

    def stopped(self) -> bool:
        return self.stop is not None and self.stop.is_set()

    def fail(self, outcome: RecordOutcome, task: FrameTask, text: str, in_row: bool = True) -> None:
        """A failed frame. ``in_row`` False: not a failure of the service (it does not count
        for the stop after failures in a row)."""
        outcome.failed += 1
        if in_row:
            self.in_row += 1
        text = scrub(f"#{outcome.number:04d} {task.camera}{task.frame}: {text}")
        if len(self.batch.failures) < KEPT_FAILURES:
            self.batch.failures.append(text)
        log.warning("VLM labels: %s", text)
        if self.in_row >= MAX_FAILURES_IN_ROW:
            self.batch.aborted = f"{self.in_row} frames failed in a row. Last failure: {text}"

    def report(self, outcome: RecordOutcome, task: FrameTask, what: str) -> None:
        self.batch.done_frames += 1
        if self.progress is not None:
            text = f"#{outcome.number:04d} {task.camera}{task.frame}: {what}"
            self.progress(self.batch.done_frames, self.batch.total_frames, text, outcome)

    def frame(self, summary: Any, outcome: RecordOutcome, task: FrameTask) -> None:
        folder = Path(summary.folder)
        if task.problem:
            self.fail(outcome, task, task.problem, in_row=False)
            self.report(outcome, task, "failed")
            return
        if task.image is None or task.width <= 0 or task.height <= 0:
            outcome.no_image += 1
            self.report(outcome, task, "no image")
            return
        request = LabelRequest(
            image=task.image,
            camera=task.camera,
            frame=task.frame,
            width=task.width,
            height=task.height,
            kinds=self.kinds,
            rotation=task.rotation,
        )
        try:
            result = self.labeller.label(request)  # long; no lock is held
        except LabellerUnavailable:
            raise
        except LabellerError as exc:
            self.fail(outcome, task, scrub(str(exc)))
            self.report(outcome, task, "failed")
            return
        except Exception as exc:  # a fault of a backend must not stop the batch
            self.fail(outcome, task, error_text(self.labeller.name, exc))
            self.report(outcome, task, "failed")
            return
        self.models.add(str(result.source_version))
        self.batch.served.add(str(result.source_version))
        try:
            # Read again: the file can have changed while the model worked.
            annotations = self.editor.read(folder).annotations
            command = to_command(annotations, result, utc_now())
        except Exception as exc:
            self.fail(outcome, task, f"{type(exc).__name__}: {exc}")
            self.report(outcome, task, "failed")
            return
        written = self.editor.submit(
            Path(summary.session_folder), int(summary.number), summary.kind, folder, command
        )
        errors = tuple(getattr(written, "errors", ()) or ())
        if errors:
            self.fail(outcome, task, "; ".join(str(getattr(e, "text", e)) for e in errors))
            self.report(outcome, task, "not written")
            return
        self.in_row = 0
        outcome.submitted = outcome.submitted or bool(getattr(written, "submitted", ()))
        outcome.examined += 1
        outcome.rejected += len(result.rejected)
        for item in result.items:
            outcome.balls += isinstance(item, NewBall)
            outcome.clubs += isinstance(item, NewClub)
            outcome.tags += isinstance(item, NewTag)
        self.report(outcome, task, f"{len(result.items)} items")


def plan_record(
    editor: Any,
    summary: Any,
    models: Iterable[str],
    *,
    kinds: Sequence[str] = KINDS,
    record: Any = None,
    frames: Iterable[FrameKey] | None = None,
    again: bool = False,
) -> tuple[list[FrameTask], int]:
    """The frames of a record to send, and the number of frames skipped (done before)."""
    folder = Path(summary.folder)
    if record is None:
        record = read_shot(folder, load_images=False)
    tasks = record_frames(folder, record, frames)
    if again:
        return tasks, 0
    annotations = editor.read(folder).annotations
    models = set(models)
    todo = [
        t
        for t in tasks
        if not examined_by(annotations, t.camera, t.frame, models, PROMPT_VERSION, kinds)
    ]
    return todo, len(tasks) - len(todo)


def run_batch(
    editor: Any,
    labeller: Labeller,
    summaries: Sequence[Any],
    *,
    kinds: Sequence[Kind] = KINDS,
    again: bool = False,
    stop: threading.Event | None = None,
    progress: Progress | None = None,
    known: Iterable[str] = (),
) -> BatchOutcome:
    """The VLM labeller on each frame of the shot records (worker thread; see the module
    text). ``again``: also the frames that the same model and prompt version examined
    before. ``progress(done, total, text, record_outcome)`` after each frame. ``known``: the
    model names that the service gave in earlier runs (for the skip)."""
    run = _Run(editor, labeller, tuple(kinds), again, stop, progress, known)
    batch = run.batch
    plans: list[tuple[Any, RecordOutcome, list[FrameTask]]] = []
    for summary in summaries:
        if getattr(summary, "kind", "shot") != "shot":
            continue
        outcome = RecordOutcome(Path(summary.folder), int(summary.number))
        batch.records.append(outcome)
        try:
            tasks, outcome.skipped = plan_record(
                editor, summary, run.models, kinds=run.kinds, again=again
            )
        except Exception as exc:
            outcome.error = f"{type(exc).__name__}: {exc}"
            continue
        plans.append((summary, outcome, tasks))
        batch.total_frames += len(tasks)
    try:
        for summary, outcome, tasks in plans:
            for task in tasks:
                if run.stopped():
                    batch.stopped = True
                    return batch
                if not again:
                    # A name of the service that this run learned can skip more frames.
                    annotations = editor.read(Path(summary.folder)).annotations
                    if examined_by(
                        annotations, task.camera, task.frame, run.models, PROMPT_VERSION, run.kinds
                    ):
                        outcome.skipped += 1
                        run.report(outcome, task, "done before")
                        continue
                run.frame(summary, outcome, task)
                if batch.aborted:
                    return batch
    except LabellerUnavailable as exc:
        batch.aborted = scrub(str(exc))
    except store.ConflictError as exc:  # not expected: the editor gives a result
        batch.aborted = f"a different program changed the image labels: {exc}"
    except Exception as exc:
        log.warning("VLM labels: the run failed", exc_info=True)
        batch.aborted = scrub(f"{type(exc).__name__}: {exc}")
    return batch
