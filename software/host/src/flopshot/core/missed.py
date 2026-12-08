"""The missed-shot dump: from the key press to the missed record (design 8.1, format section 8,
controller link section 7.6). Pure code: the core gives the lines and the clock values."""

from __future__ import annotations

from dataclasses import dataclass, field

from flopshot.core.clock import AppClock
from flopshot.core.radar import DEFAULT_BLOCK_US, DetChunk, join_detector, join_radar
from flopshot.core.shots import ShotContext, link_lines
from flopshot.link.clock import ClockRelation
from flopshot.link.protocol import Dump, DumpEnd, DumpRadar
from flopshot.storage.model import (
    AppInfo,
    ClockInfo,
    ControllerInfo,
    DetectorInfo,
    MissedRecord,
    RadarInfo,
)

OK = "ok"
INCOMPLETE = "incomplete"
FAILED = "failed"


@dataclass(slots=True)
class OpenDump:
    ctx: ShotContext
    press_ns: int
    deadline_ns: int
    request_sent: bool = False
    acked: bool = False
    dump_no: int | None = None
    head: Dump | None = None
    radar: dict[int, DumpRadar] = field(default_factory=dict)
    det: dict[int, DetChunk] = field(default_factory=dict)
    end: DumpEnd | None = None
    lines: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    last_progress_ns: int = 0

    @property
    def number(self) -> int:
        return self.ctx.number

    @property
    def radar_expected(self) -> int | None:
        value = None if self.head is None else self.head.radar.get("chunks")
        return value if isinstance(value, int) else None

    @property
    def det_expected(self) -> int | None:
        value = None if self.head is None else self.head.det.get("chunks")
        return value if isinstance(value, int) else None

    def owns(self, dump_no: int | None) -> bool:
        return dump_no is not None and dump_no == self.dump_no


def _int(d: dict, key: str) -> int | None:
    v = d.get(key)
    return v if isinstance(v, int) and not isinstance(v, bool) else None


def dump_status(d: OpenDump, radar_received: int, det_received: int, clean: bool) -> str:
    if d.head is None and not d.radar and not d.det:
        return FAILED
    if radar_received == 0 and det_received == 0:
        return FAILED
    complete = (
        d.head is not None
        and d.end is not None
        and d.end.complete is True
        and radar_received == d.radar_expected
        and det_received == d.det_expected
        and clean
    )
    return OK if complete else INCOMPLETE


def build_missed_record(
    d: OpenDump,
    *,
    session_id: str,
    app: AppInfo,
    clock: AppClock,
    relation: ClockRelation | None,
    created_ns: int,
) -> tuple[MissedRecord, list[str]]:
    """The missed record and the problems (for the error event). Never raises for bad data."""
    problems = list(d.errors)
    head = d.head
    hr = head.radar if head is not None else {}
    hd = head.det if head is not None else {}
    radar = join_radar(d.radar, _int(hr, "fs"), _int(hr, "first_us"), _int(hr, "n"))
    problems.extend(radar.errors)
    block_us = _int(hd, "block_us") or DEFAULT_BLOCK_US
    det = join_detector(d.det.values(), _int(hd, "first_us"), _int(hd, "n"), block_us)
    problems.extend(det.errors)
    status = dump_status(d, radar.received, det.received, not radar.errors and not det.errors)
    expected = d.radar_expected
    if status == FAILED:
        radar_info = RadarInfo("none", chunks_expected=expected, chunks_received=0)
        detector = DetectorInfo(block_us if head else None, _int(hd, "first_us"), _int(hd, "n"))
    else:
        radar_status = "ok" if expected is not None and radar.received == expected else INCOMPLETE
        if radar.samples is None:
            radar_status = "none"
        radar_info = RadarInfo(
            status=radar_status,
            fs=radar.fs,
            first_us=radar.first_us,
            n=radar.n,
            missing=_int(hr, "missing"),
            chunks_expected=expected,
            chunks_received=radar.received,
            samples=radar.samples,
        )
        detector = DetectorInfo(block_us, det.first_us, det.n, det.values)
        if expected is not None and radar.received < expected:
            problems.append(f"{radar.received} of {expected} dump_radar records arrived")
        det_expected = d.det_expected
        if det_expected is not None and det.received < det_expected:
            problems.append(f"{det.received} of {det_expected} dump_det records arrived")
    if d.end is not None and d.end.complete is False:
        problems.append(f"the controller stopped the dump: {d.end.reason or 'no reason given'}")
    ctx = d.ctx
    record = MissedRecord(
        number=ctx.number,
        session_id=session_id,
        created_utc=clock.utc_text(created_ns),
        app=app,
        controller=ControllerInfo(ctx.fw, ctx.proto, ctx.boot, ctx.boot_id, None),
        clock=None if relation is None else ClockInfo.from_relation(relation, clock),
        press_utc=clock.utc_text(d.press_ns),
        dump_record=None if head is None else dict(head.raw),
        dump_end=None if d.end is None else dict(d.end.raw),
        radar=radar_info,
        detector=detector,
        status=status,
        link_lines=link_lines(d.lines),
        labels=ctx.labels,
    )
    return record, problems
