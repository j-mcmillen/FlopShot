"""The shot browser and the dataset package (contract of milestone 6).

``DatasetApi`` collects the names of ``flopshot.dataset`` that the browser uses. The window
gets one ``DatasetApi`` object; ``load_api()`` makes it from the real package. Tests give a
fake. Thus the browser module imports ``flopshot.dataset`` only when a window opens.

``ProxyRunningSession`` is the ``RunningSession`` of the contract: the editor gives it the new
labels of a record of the session that this app records, and it sends them to the core as
``EditRecordLabels`` (the core writes them in its storage writer thread, in order with its own
label changes). The editor runs in a worker thread of the browser; ``submit_labels`` only puts
the command into a queue. The browser window sends it from the UI thread (``post``).
``submit_annotation_command`` does the same for one command of the image label store
(``EditRecordAnnotations``, format section 5.9.9) and gives a future of its result.
"""

from __future__ import annotations

import inspect
import itertools
import threading
from collections.abc import Callable
from concurrent.futures import Future
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from flopshot.core import commands as cmd


@dataclass(frozen=True, slots=True)
class DatasetApi:
    """The functions and classes of ``flopshot.dataset`` (names of the contract)."""

    DataIndex: Callable[[Path], Any]  # noqa: N815 (contract name)
    Filter: Callable[..., Any]  # noqa: N815 (contract name)
    apply: Callable[[Any, Any], list[Any]]
    LabelEdit: Callable[[str, Any], Any]  # noqa: N815 (contract name)
    Editor: Callable[[Any, Any], Any]  # noqa: N815 (contract name)
    session_stats: Callable[[Any], Any]
    write_csv: Callable[[Any, Path], Any]
    write_report: Callable[[Any, Any, Path], Path]
    export_manifest: Callable[..., Any]


def load_api() -> DatasetApi:
    """The real dataset package (imported here, not at the import of the UI)."""
    from flopshot.dataset import edit, export, index, stats

    return DatasetApi(
        DataIndex=index.DataIndex,
        Filter=index.Filter,
        apply=index.apply,
        LabelEdit=edit.LabelEdit,
        Editor=edit.Editor,
        session_stats=stats.session_stats,
        write_csv=stats.write_csv,
        write_report=stats.write_report,
        export_manifest=export.export_manifest,
    )


def description_keyword(function: Callable[..., Any]) -> str | None:
    """The name of the parameter of ``export_manifest`` for the filter description, if it has
    one. The contract lists the description in export.json but not in the signature."""
    try:
        parameters = inspect.signature(function).parameters
    except (TypeError, ValueError):
        return None
    for name in ("filter_description", "description"):
        if name in parameters:
            return name
    return None


Post = Callable[..., None]

#: The request numbers of ``EditRecordLabels`` (unique in the app).
_requests = itertools.count(1)


class ProxyRunningSession:
    """``RunningSession`` of the contract for the session that this app records.

    One object for each running session. ``folder``: the session folder. ``submit_labels``
    can run in any thread: it gives the command to ``post`` (a queue that the UI thread
    empties, also when the window closes) and returns True. ``send`` gives the command to the
    core with a new request number: the UI thread calls it. ``on_sent(request, number)``: the
    core got the command (its ``LabelEditResult`` follows); ``on_not_sent(number, why)``: it
    did not.

    The object keeps the labels that the core announced (``LabelsChanged``) for each record:
    ``known_labels`` gives them to the editor (a worker thread), and the window shows them
    until labels.json has them. A lock protects them.
    """

    def __init__(
        self,
        folder: Path,
        post: Post,
        command: Callable[[Any], bool],
        on_not_sent: Callable[[int, str], None],
        on_sent: Callable[[int, int], None] | None = None,
    ) -> None:
        self.folder = Path(folder)
        self._post = post
        self._command = command
        self._on_not_sent = on_not_sent
        self._on_sent = on_sent
        self._lock = threading.Lock()
        self._labels: dict[int, Any] = {}

    # ----- the labels that the core announced ---------------------------------------------------

    def known_labels(self, number: int) -> Any:
        """The labels of the last ``LabelsChanged`` of the record, or None (any thread)."""
        with self._lock:
            return self._labels.get(number)

    def remember(self, number: int, labels: Any) -> None:
        with self._lock:
            self._labels[number] = labels

    def forget(self, number: int) -> None:
        """labels.json of the record was not written: read it from the disk again."""
        with self._lock:
            self._labels.pop(number, None)

    def known(self) -> dict[int, Any]:
        """A copy of all the announced labels (number -> labels)."""
        with self._lock:
            return dict(self._labels)

    # ----- commands -----------------------------------------------------------------------------

    def submit_labels(self, number: int, kind: str, labels: Any) -> bool:
        self._post(lambda: self.send(number, kind, labels), keep=True)
        return True

    def submit_annotation_command(self, number: int, kind: str, command: Any) -> Future[Any]:
        """Any thread: one command of the image label store to the core
        (``EditRecordAnnotations``). The future gets the new content of annotations.json, or
        the exception of the write; ``AnnotationEditor`` waits for it."""
        done: Future[Any] = Future()
        self._post(lambda: self.send_annotations(number, kind, command, done), keep=True)
        return done

    def send_annotations(self, number: int, kind: str, command: Any, done: Future[Any]) -> bool:
        """UI thread: ``EditRecordAnnotations`` to the core. False if the core did not get it
        (the future then gets the reason)."""
        try:
            make = cmd.EditRecordAnnotations
            sent = self._command(
                make(number=number, kind=kind, command=command, done=done, folder=self.folder)
            )
        except Exception as exc:
            done.set_exception(RuntimeError(f"{type(exc).__name__}: {exc}"))
            return False
        if sent is False:
            done.set_exception(RuntimeError(ENDED_TEXT))
            return False
        return True

    def submit_reference_command(self, number: int, kind: str, command: Any) -> Future[Any]:
        """Any thread: one command for reference.json to the core (``EditRecordReference``). The
        future gets the new content, or the exception of the write."""
        done: Future[Any] = Future()
        self._post(lambda: self.send_reference(number, kind, command, done), keep=True)
        return done

    def send_reference(self, number: int, kind: str, command: Any, done: Future[Any]) -> bool:
        """UI thread: ``EditRecordReference`` to the core. False if the core did not get it (the
        future then gets the reason)."""
        try:
            sent = self._command(cmd.EditRecordReference(number, kind, command, done, self.folder))
        except Exception as exc:
            done.set_exception(RuntimeError(f"{type(exc).__name__}: {exc}"))
            return False
        if sent is False:
            done.set_exception(RuntimeError(ENDED_TEXT))
            return False
        return True

    def send(self, number: int, kind: str, labels: Any) -> bool:
        """UI thread: ``EditRecordLabels`` to the core. False if the core did not get it."""
        request = next(_requests)
        try:
            make = cmd.EditRecordLabels
            command = make(number=number, kind=kind, labels=labels, request=request)
            sent = self._command(command) is not False
        except Exception as exc:
            self._on_not_sent(number, f"{type(exc).__name__}: {exc}")
            return False
        if not sent:
            self._on_not_sent(number, ENDED_TEXT)
            return False
        if self._on_sent is not None:
            self._on_sent(request, number)
        return sent


#: The reason of a change that the app did not send: the session ended (or ends now).
ENDED_TEXT = "The session ended. Do the change again."
