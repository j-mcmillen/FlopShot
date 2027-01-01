"""Issue #605: the banner of the main window shows what to do when the camera calibration is active
and the next arm would have no ball gate, also in the smallest window and without fonts."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
from test_ui_main_window import NO_FONTS_CONF
from ui_rig import UiRig, font_boxes, process_events

from flopshot.core import outputs as out
from flopshot.core.tee import MIXED_MODES
from flopshot.core.tee_fw import OLD_FIRMWARE
from flopshot.core.watch_light import NO_GATE, NO_GATE_OLD, NO_GATE_SETTINGS

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")

ACTION = "End the camera calibration or set a tee zone."
OLD_ACTION = "End the camera calibration."  # this firmware has no ball gate
REASONS = [
    NO_GATE.format(why="The tee watcher is off."),
    NO_GATE.format(why="No tee zone: set a zone on the page Tee zones."),
    NO_GATE.format(why=MIXED_MODES),
    NO_GATE_OLD.format(why=f"{OLD_FIRMWARE}."),
    NO_GATE.format(why=NO_GATE_SETTINGS),
]


@pytest.mark.parametrize("size", [(1366, 768), (1366, 698), None], ids=["768", "698", "minimum"])
@pytest.mark.parametrize("reason", REASONS, ids=["off", "zone", "modes", "firmware", "settings"])
def test_the_banner_shows_the_action(
    tmp_path: Path, reason: str, size: tuple[int, int] | None
) -> None:
    with UiRig(tmp_path) as rig:
        app = rig.start()
        window = rig.window
        window.resize(*(size or (1, 1)))
        process_events()
        minimum = window.minimumSizeHint()
        assert window.width() == (size[0] if size else max(minimum.width(), window.minimumWidth()))
        now = app.clock.now_ns()
        rig.emit(out.LinkStatus(now, True, True, "connected"))
        rig.emit(*(out.CameraStatus(now, c, True, "stream", "ok") for c in ("a", "b")))
        rig.emit(out.ArmState(now, False, "idle", "not armed", can_arm=False, reason=reason))
        banner = window.top_bar.banner
        shown = " ".join(banner.action_lines)
        action = OLD_ACTION if OLD_FIRMWARE in reason else ACTION
        print(window.size(), banner.size(), banner.action_px, font_boxes()[0], shown)
        assert banner.state.word == "NOT READY" and shown.startswith(action), shown


def test_the_same_without_fonts(tmp_path: Path) -> None:
    """Each character is a box of 1 em, as on the Windows runner (tests/fit_without_fonts.py)."""
    (tmp_path / "fonts").mkdir()
    conf = tmp_path / "fonts.conf"
    text = NO_FONTS_CONF.format(fonts=tmp_path / "fonts", cache=tmp_path / "cache")
    conf.write_text(text, encoding="utf-8", newline="\n")
    test = test_the_banner_shows_the_action.__name__
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-rP", f"{Path(__file__).resolve()}::{test}"],
        cwd=Path(__file__).resolve().parents[1],
        env={**os.environ, "FONTCONFIG_FILE": str(conf), "QT_QPA_PLATFORM": "offscreen"},
        capture_output=True,
        text=True,
        timeout=240,
        check=False,
    )
    assert result.returncode == 0 and "15 passed" in result.stdout, result.stdout[-6000:]
