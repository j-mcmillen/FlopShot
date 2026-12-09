"""The missed-shot key in the core thread (design 8.1, 7.2; controller link 7.6).

One dump at a time. The key press gives the record number and the press time at once; the
``dump`` request runs in the link job thread. The lines of the dump come in the core queue
between the lines of the shots: the dump number separates them. The dump ends with
``dump_end``, or as incomplete/failed: a refused request, a lost link, a restart, 30 s
without ``dump_end``, the session end. Each end gives a missed record; never only an
empty ``.partial`` folder.
"""

from __future__ import annotations

import logging
from dataclasses import replace
from typing import Protocol

from flopshot.core.clock import AppClock
from flopshot.core.config import CoreConfig
from flopshot.core.missed import OK, OpenDump, build_missed_record
from flopshot.core.radar import DetChunk
from flopshot.core.shots import ShotContext
from flopshot.link.client import LinkError, LinkNotConnected, Reply, RequestTimeout
from flopshot.link.clock import ClockRelation
from flopshot.link.protocol import Ack, Dump, DumpDet, DumpEnd, DumpGated, DumpRadar
from flopshot.storage.model import AppInfo, MissedRecord

log = logging.getLogger(__name__)

DumpLine = Dump | DumpRadar | DumpDet | DumpEnd | DumpGated
LOST_HEADER_TEXT = "the dump record is lost; the dump number comes from the first dump_radar record"

WAIT_TEXT = "A missed-shot transfer is in progress. Wait until it ends, then push the key again."


class Host(Protocol):
    config: CoreConfig
    session_id: str
    app: AppInfo

    def now_ns(self) -> int: ...

    def clock_for_records(self) -> AppClock: ...

    def relation(self, boot_id: int | None) -> ClockRelation | None: ...

    def new_context(self, kind: str) -> ShotContext | None: ...

    def request_dump(self, seconds: int) -> None: ...

    def dump_progress(self, d: OpenDump, text: str) -> None: ...

    def dump_finished(
        self, record: MissedRecord, problems: list[str], reason: str | None
    ) -> None: ...

    def info(self, source: str, text: str) -> None: ...

    def error(self, source: str, text: str) -> None: ...


class DumpManager:
    def __init__(self, host: Host) -> None:
        self.host = host
        self.current: OpenDump | None = None

    @property
    def active(self) -> bool:
        return self.current is not None

    def press(self, press_ns: int) -> bool:
        """The missed-shot key. False (and a "wait" message) if a dump is in progress."""
        if self.current is not None:
            self.host.info("missed", WAIT_TEXT)
            return False
        ctx = self.host.new_context("missed")
        if ctx is None:
            return False
        cfg = self.host.config
        self.current = OpenDump(ctx, press_ns, press_ns + round(cfg.dump_timeout_s * 1e9))
        self.current.request_sent = True
        self.host.request_dump(cfg.dump_seconds)
        self.host.dump_progress(self.current, "Missed shot: receiving data")
        return True

    # ------------------------------------------------------------------ request result

    def on_request_done(self, reply: Reply | None, error: BaseException | None) -> None:
        d = self.current
        if d is None:
            return
        if error is not None:
            if isinstance(error, RequestTimeout):
                # The firmware can still send the dump: wait for it until the time limit.
                d.errors.append(f"no ack for the dump request: {error}")
                return
            if isinstance(error, LinkNotConnected):
                self.finish(f"the link is not connected: {error}")
                return
            if isinstance(error, LinkError):
                self.finish(f"the dump request failed: {error}")
                return
            self.finish(f"the dump request failed: {type(error).__name__}: {error}")
            return
        if reply is None:
            return
        if not reply.ok:
            self.finish(f"the controller refused the dump: {reply.text}")
            return
        d.acked = True

    # ------------------------------------------------------------------ lines

    def on_ack_line(self, line: str, ack: Ack) -> None:
        d = self.current
        if d is not None and ack.cmd == "dump" and d.head is None:
            d.lines.append(line)

    def on_line(self, boot_id: int | None, t_ns: int, line: str, item: DumpLine) -> None:
        d = self.current
        if d is None or boot_id != d.ctx.boot_id:
            return
        if isinstance(item, Dump):
            if d.dump_no is not None or item.dump is None:
                return  # not the dump of this key press
            d.dump_no, d.head = item.dump, item
            d.lines.append(line)
            return
        if isinstance(item, DumpGated):
            # Protocol 3: the gated triggers of the window (no dump number; the firmware does
            # one dump at a time). It goes into link.txt of the missed-shot record.
            if d.dump_no is not None:
                d.lines.append(line)
            return
        if d.dump_no is None and isinstance(item, DumpRadar) and item.dump is not None:
            # The dump record is lost: the first dump_radar after the key press gives the dump
            # number (the firmware does one dump at a time). The record is "incomplete".
            d.dump_no = item.dump
            d.errors.append(LOST_HEADER_TEXT)
        if not d.owns(item.dump):
            return
        d.lines.append(line)
        if isinstance(item, DumpRadar):
            if item.seq is None:
                d.errors.append("a dump_radar record without seq")
            else:
                d.radar[item.seq] = item
        elif isinstance(item, DumpDet):
            if item.seq is None:
                d.errors.append("a dump_det record without seq")
            else:
                d.det[item.seq] = DetChunk(item.seq, item.of, item.first_us, list(item.v))
        elif isinstance(item, DumpEnd):
            d.end = item
            self.finish(None)
            return
        if t_ns - d.last_progress_ns >= round(self.host.config.dump_progress_s * 1e9):
            d.last_progress_ns = t_ns
            self.host.dump_progress(d, "Missed shot: receiving data")

    # ------------------------------------------------------------------ time and end

    def on_tick(self, now_ns: int) -> None:
        d = self.current
        if d is not None and now_ns >= d.deadline_ns:
            limit = self.host.config.dump_timeout_s
            self.finish(f"no dump_end record in {limit:g} s")

    def finish(self, reason: str | None) -> None:
        """Make the missed record of the current dump. ``reason``: why it ended early."""
        d = self.current
        if d is None:
            return
        self.current = None
        built = self._build(d)
        if built is None:
            return
        record, problems = built
        if reason is not None:
            problems.insert(0, reason)
        if record.status != OK and not problems:
            problems.append(f"the dump is {record.status}")
        self.host.dump_finished(record, problems, reason)

    def _build(self, d: OpenDump) -> tuple[MissedRecord, list[str]] | None:
        """The missed record, also when the data makes the build fail: then a record without
        the dump data (status "failed"; link.txt has all lines). Never lost for bad data."""
        host = self.host
        first_error: str | None = None
        for k, attempt in enumerate((d, replace(d, head=None, radar={}, det={}, end=None))):
            try:
                record, problems = build_missed_record(
                    attempt,
                    session_id=host.session_id,
                    app=host.app,
                    clock=host.clock_for_records(),
                    relation=host.relation(d.ctx.boot_id),
                    created_ns=host.now_ns(),
                )
            except Exception as exc:  # MemoryError too: bad numbers in a record
                log.exception("missed record %s: build failed", d.number)
                if first_error is None:
                    first_error = f"{type(exc).__name__}: {exc}"
                continue
            if k > 0:
                problems.insert(
                    0,
                    f"the record could not be built ({first_error}); it is written without the "
                    "dump data (link.txt has all lines)",
                )
            return record, problems
        host.error("core", f"missed record {d.number} could not be built: {first_error}")
        return None
