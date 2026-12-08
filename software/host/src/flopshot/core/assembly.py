"""Shot assembly in the core thread (design sections 7 and 7.2).

``ShotAssembly`` keeps the open shots, closes them (``shot_end``, the 3 s time limits, a
restart, the session end), matches the frames and gives the finished records to the core.
It uses the core through the small ``Host`` protocol, so the tests can drive it alone.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable
from typing import Protocol

from flopshot.cameras.interface import CameraId, CameraMode, Frame
from flopshot.core.clock import AppClock
from flopshot.core.config import CoreConfig
from flopshot.core.frames import FrameSource, FrameStore
from flopshot.core.radar import DetChunk
from flopshot.core.shots import (
    CLOSED_END,
    CLOSED_LOST_SHOT,
    CLOSED_RESTART,
    CLOSED_SESSION_END,
    CLOSED_TIMEOUT,
    CameraContext,
    OpenShot,
    ShotContext,
    ShotKey,
    build_shot_record,
    camera_triggers,
    fill_slots,
    make_slots,
)
from flopshot.link.clock import ClockRelation
from flopshot.link.protocol import Radar, Shot, ShotDet, ShotEnd
from flopshot.storage.model import AppInfo, ShotRecord

DONE_MEMORY = 256  # finished shot keys that the assembly remembers (late lines)

CLOSE_TEXT = {
    CLOSED_TIMEOUT: "no shot_end record in the time limit; the record has the data that arrived",
    CLOSED_LOST_SHOT: "the shot record is lost; the record has the data that arrived",
    CLOSED_RESTART: "the controller restarted during the shot",
    CLOSED_SESSION_END: "the session ended before the shot was complete",
}


class Host(Protocol):
    """What the assembly needs from the core."""

    config: CoreConfig
    store: FrameStore
    frames: FrameSource
    session_id: str
    app: AppInfo

    def now_ns(self) -> int: ...

    def clock_for_records(self) -> AppClock: ...

    def relation(self, boot_id: int | None) -> ClockRelation | None: ...

    def camera_mode(self, camera: CameraId) -> CameraMode: ...

    def new_context(self, kind: str) -> ShotContext | None: ...

    def radar_pre_ms(self) -> int: ...

    def shot_started(self, number: int, shot_id: int | None) -> None: ...

    def shot_finished(self, record: ShotRecord, problems: list[str], reason: str) -> None: ...

    def warn(self, source: str, text: str) -> None: ...


ShotLine = Shot | Radar | ShotDet | ShotEnd


class ShotAssembly:
    def __init__(self, host: Host) -> None:
        self.host = host
        self.shots: dict[ShotKey, OpenShot] = {}
        self._done: deque[ShotKey] = deque()
        self._done_set: set[ShotKey] = set()
        self._refused: set[ShotKey] = set()

    # ------------------------------------------------------------------ lines

    def on_line(self, boot_id: int | None, t_ns: int, line: str, item: ShotLine) -> None:
        shot_id = item.id
        if shot_id is None:
            self.host.warn("link", f"a {item.t} record without a shot number: {line[:80]}")
            return
        key: ShotKey = (boot_id, shot_id)
        if key in self._refused:
            return
        if key in self._done_set:
            self.host.warn("link", f"a late {item.t} record of shot {shot_id}; it is ignored")
            return
        open_shot = self.shots.get(key)
        if open_shot is not None and open_shot.closed:
            self.host.warn("link", f"a {item.t} record of shot {shot_id} after its record closed")
            return
        if open_shot is None:
            ctx = self.host.new_context("shot")
            if ctx is None:
                self._refused.add(key)
                return
            open_shot = OpenShot(key, ctx, t_ns, t_ns)
            self.shots[key] = open_shot
            self.host.shot_started(ctx.number, shot_id)
        open_shot.lines.append(line)
        open_shot.last_ns = t_ns
        if isinstance(item, Shot):
            if open_shot.shot is not None:
                open_shot.errors.append("a second shot record with the same number")
            else:
                open_shot.shot = item
        elif isinstance(item, Radar):
            if item.seq is None:
                open_shot.errors.append("a radar record without seq")
            else:
                open_shot.radar[item.seq] = item
        elif isinstance(item, ShotDet):
            if item.seq is None:
                open_shot.errors.append("a shot_det record without seq")
            else:
                open_shot.det[item.seq] = DetChunk(item.seq, item.of, item.first_us, list(item.v))
        elif isinstance(item, ShotEnd):
            open_shot.end = item
            open_shot.end_received_ns = t_ns
            # Design 7.2: with no shot record, the core waits the full time (on_tick).
            if open_shot.shot is not None:
                self.close(open_shot, CLOSED_END, t_ns)
        self.try_complete()

    # ------------------------------------------------------------------ closing

    def close(self, open_shot: OpenShot, reason: str, now_ns: int) -> None:
        if open_shot.closed:
            return
        cfg = self.host.config
        open_shot.close_reason = reason
        open_shot.end_ns = open_shot.end_received_ns if reason == CLOSED_END else now_ns
        assert open_shot.end_ns is not None
        if reason == CLOSED_SESSION_END:
            open_shot.deadline_ns = now_ns
        else:
            open_shot.deadline_ns = open_shot.end_ns + round(cfg.frame_wait_s * 1e9)
        make_slots(open_shot, self.host.radar_pre_ms())

    def on_tick(self, now_ns: int) -> None:
        cfg = self.host.config
        for open_shot in list(self.shots.values()):
            if open_shot.closed:
                continue
            if open_shot.shot is None:
                if now_ns - open_shot.first_ns >= round(cfg.lost_shot_wait_s * 1e9):
                    self.close(open_shot, CLOSED_LOST_SHOT, now_ns)
            elif now_ns - open_shot.last_ns >= round(cfg.shot_end_timeout_s * 1e9):
                self.close(open_shot, CLOSED_TIMEOUT, now_ns)
        self.try_complete(now_ns)

    def close_all(self, reason: str, force: bool = False) -> None:
        """Close all open shots. ``force``: do not wait for missing frames."""
        now = self.host.now_ns()
        for open_shot in list(self.shots.values()):
            self.close(open_shot, reason, now)
            if force:
                open_shot.deadline_ns = now
        self.try_complete(now)

    # ------------------------------------------------------------------ matching

    def _first_trigger_ns(self, open_shot: OpenShot) -> int | None:
        if open_shot.shot is None:
            return None
        relation = self.host.relation(open_shot.key[0])
        triggers, _ = camera_triggers(open_shot.shot)
        if relation is None or not triggers:
            return None
        return relation.to_app_ns(min(triggers))

    def try_complete(self, now_ns: int | None = None) -> None:
        """Match frames to the closed shots, oldest first; finish the complete ones."""
        if not any(s.closed for s in self.shots.values()):
            return
        now = self.host.now_ns() if now_ns is None else now_ns
        cfg = self.host.config
        ordered = sorted(self.shots.values(), key=lambda s: s.ctx.number)
        starts = [(s.ctx.number, self._first_trigger_ns(s)) for s in ordered]
        take: Callable[[Frame], None] = self._take
        for open_shot in ordered:
            if not open_shot.closed:
                continue
            later = [t for n, t in starts if n > open_shot.ctx.number and t is not None]
            done = fill_slots(
                open_shot,
                self.host.store,
                self.host.relation(open_shot.key[0]),
                now,
                lambda camera: cfg.window_ms(self.host.camera_mode(camera)),
                min(later) if later else None,
                round(cfg.frame_delivery_margin_s * 1e9),
                take,
            )
            if done:
                self._finish(open_shot)

    def _take(self, frame: Frame) -> None:
        self.host.store.use(frame)
        self.host.frames.take(frame.camera, frame.sequence)

    def _finish(self, open_shot: OpenShot) -> None:
        host = self.host
        del self.shots[open_shot.key]
        self._remember_done(open_shot.key)
        cameras = {
            c: CameraContext(
                host.frames.identity(c), host.frames.settings(c), host.frames.connected(c)
            )
            for c in ("a", "b")
        }
        record, problems = build_shot_record(
            open_shot,
            session_id=host.session_id,
            app=host.app,
            clock=host.clock_for_records(),
            relation=host.relation(open_shot.key[0]),
            cameras=cameras,
            created_ns=host.now_ns(),
            mic_distance_m=host.config.mic_distance_m,
        )
        problems = list(open_shot.errors) + problems
        reason = open_shot.close_reason or CLOSED_END
        if reason != CLOSED_END:
            problems.insert(0, CLOSE_TEXT.get(reason, reason))
        host.shot_finished(record, problems, reason)

    def _remember_done(self, key: ShotKey) -> None:
        self._done.append(key)
        self._done_set.add(key)
        while len(self._done) > DONE_MEMORY:
            self._done_set.discard(self._done.popleft())
