"""The reader of the send events of a session: which shots went to OpenGolfSim (issue #425;
shot record format, section 6.2, event ``opengolfsim_send``).

The app writes one event for each finished send attempt (``EventLog.opengolfsim_send`` with the
fields of ``flopshot.output.sendstate.SendEvent``). This module only reads them. It opens no
connection and it has no Qt. The command ``flopshot-opengolfsim-send`` uses it to skip the shots
that were sent. That command writes no event for its own sends.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from flopshot.output.opengolfsim import SendKind
from flopshot.output.sendstate import OUTCOME_SENT, SEND_EVENT_TYPE
from flopshot.storage import names
from flopshot.storage.reader import read_events

__all__ = [
    "damaged_send_events",
    "possibly_sent_records",
    "read_send_events",
    "send_events",
    "sent_records",
]


def _usable(event: Mapping[str, Any]) -> bool:
    """The event has the fields that identify a send. ``record`` is null for the test shot, but
    the field must be there."""
    if event.get("type") != SEND_EVENT_TYPE or "record" not in event:
        return False
    if not all(isinstance(event.get(k), str) and event[k] for k in ("utc", "outcome", "kind")):
        return False
    record = event["record"]
    return record is None or (type(record) is int and record >= 1)  # not a bool


def send_events(events: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """The ``opengolfsim_send`` events of ``events``, in their order, also those of the test
    shot (``record`` None).

    An event without a good ``utc``, ``record``, ``outcome`` or ``kind`` is skipped. The other
    fields are not examined: read them with ``get``. A value of ``outcome`` or ``kind`` that this
    program does not know is kept (shot record format, section 10)."""
    return [dict(e) for e in events if _usable(e)]


def sent_records(events: Iterable[Mapping[str, Any]]) -> dict[int, dict[str, Any]]:
    """For each record number, the last send event with the outcome ``"sent"``.

    A later attempt that did not go does not remove the record: OpenGolfSim has the shot. The
    test shot is not a record."""
    return {
        e["record"]: e
        for e in send_events(events)
        if e["record"] is not None and e["outcome"] == OUTCOME_SENT
    }


def possibly_sent_records(events: Iterable[Mapping[str, Any]]) -> dict[int, dict[str, Any]]:
    """For each record number that is not in ``sent_records``, the last send event of the kind
    ``"failed"``: a fault during or after the write, thus OpenGolfSim possibly has the shot."""
    found = send_events(events)
    sent = sent_records(found)
    return {
        e["record"]: e
        for e in found
        if e["record"] is not None and e["record"] not in sent and e["kind"] == SendKind.FAILED
    }


def damaged_send_events(events: Iterable[Mapping[str, Any]]) -> int:
    """The number of ``opengolfsim_send`` events that ``send_events`` skips."""
    return sum(1 for e in events if e.get("type") == SEND_EVENT_TYPE and not _usable(e))


def read_send_events(folder: Path) -> list[dict[str, Any]]:
    """``send_events`` of a session folder. It reads only ``events.jsonl``: no file gives an
    empty list, and a damaged line is skipped. ``OSError`` if the file cannot be read."""
    events, _bad = read_events(Path(folder) / names.EVENTS_JSONL)
    return send_events(events)
