"""Play a synthetic session as live shots (task V2-T7, issue #131): the parts of
``flopshot-record --sim --play`` and ``flopshot --sim --play`` around the session player.

- Only with the simulated controller: ``check_play_options`` refuses ``--play`` without
  ``--sim`` (also with ``--port`` or ``--tcp``). A session is never played to a real
  controller.
- ``load_player`` reads the session (``flopshot.sim.play.load_source``) and makes the player.
- ``played_params`` gives the new session the synthetic mark of the source with ``played``
  (shot record format section 6.1): the new session does not mix with real sessions.
- ``TruthWriter`` is a listener of the core: at ``ShotStarted`` of a played shot it queues a
  task of the storage writer that writes ``truth.json`` into the ``.partial`` folder of the
  record, before the record (shot record format sections 3 and 13.1). The task is in queue
  order before the record: thus a complete record has its truth. The times of the truth move
  with the offset of the played record (section 13.5). A played shot with a ``stop`` or a
  ``disarm`` before its first flash has no truth (no flash fired, issue #167): the writer
  writes no ``truth.json`` for it.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

from flopshot import __version__
from flopshot.core import outputs as out
from flopshot.core.app import SessionParams
from flopshot.sim.play import PLAY_SIM_ONLY, PlayError, SessionPlayer, load_source
from flopshot.storage.fileio import fsync_dir, json_text, write_bytes_durable
from flopshot.storage.model import SYNTHETIC_FIELD
from flopshot.storage.names import SHOT, TRUTH_JSON, record_path


def check_play_options(play: Path | None, sim: bool) -> str | None:
    """The error text for ``--play`` without ``--sim``, else None."""
    if play is not None and not sim:
        return PLAY_SIM_ONLY
    return None


def load_player(
    folder: Path,
    *,
    every_s: float | None = None,
    speed: float = 1.0,
    calibration_frames: int = 0,
    progress: Any = None,
) -> SessionPlayer:
    """The player of the synthetic session in ``folder``. ``PlayError`` if it cannot be
    played."""
    source = load_source(Path(folder))
    return SessionPlayer(
        source,
        every_s=every_s,
        speed=speed,
        calibration_frames=calibration_frames,
        progress=progress,
    )


def played_params(params: SessionParams, player: SessionPlayer) -> SessionParams:
    """``params`` with the synthetic mark of the played session in ``session.json``."""
    extra = dict(params.extra)
    extra[SYNTHETIC_FIELD] = player.session_mark(__version__)
    return dataclasses.replace(params, extra=extra)


class TruthWriter:
    """A listener of the core (it runs in the core thread and only queues a writer task)."""

    def __init__(self, player: SessionPlayer) -> None:
        self.player = player
        self.app: Any = None
        self.queued: list[int] = []  # record numbers (tests)
        self.no_truth: list[int] = []  # record numbers without truth (no flash fired)

    def bind(self, app: Any) -> None:
        self.app = app

    def __call__(self, event: object) -> None:
        if not isinstance(event, out.ShotStarted) or event.shot_id is None:
            return
        app = self.app
        shot = self.player.played_shot(event.shot_id)
        if app is None or shot is None or app.writer is None or app.session is None:
            return
        session = app.session
        truth = shot.truth_for(event.number, session.session_id, self.player.source.session_id)
        if truth is None:
            self.no_truth.append(event.number)
            return
        data = json_text(truth).encode("utf-8")
        partial = record_path(session.folder, event.number, SHOT, partial=True)

        def write() -> None:
            write_bytes_durable(partial / TRUTH_JSON, data)
            fsync_dir(partial)

        app.writer.submit_task(write, name=f"truth.json of record {event.number}")
        self.queued.append(event.number)


__all__ = [
    "PLAY_SIM_ONLY",
    "PlayError",
    "TruthWriter",
    "check_play_options",
    "load_player",
    "played_params",
]
