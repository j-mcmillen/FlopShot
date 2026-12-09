"""Child process of test_the_window_fits_with_one_em_for_each_character (test_ui_main_window).

The offscreen platform of the Windows runner of CI has no fonts: each character (a space too)
is a box of 1 em. The parent starts this script with an empty fontconfig configuration, which
gives the same boxes on Linux (the font database of Qt is made once for each process, thus a
child process). Arguments: a temporary folder. Exit code 0: the window fits the screen.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path.insert(0, str(Path(__file__).resolve().parent))

from PySide6.QtGui import QFont, QFontMetrics  # noqa: E402
from test_ui_main_window import (  # noqa: E402
    assert_fits_the_screen,
    fill_with_long_texts,
)
from ui_rig import UiRig, qapp  # noqa: E402

from flopshot.core.outputs import DiskStatusEvent  # noqa: E402

#: Characters of different widths in a normal font.
PROBE = ("i", "M", " ", "W", "1", ".")


def main(folder: Path) -> int:
    app = qapp()
    font = QFont(app.font())
    font.setPointSize(14)
    font.setBold(True)
    fm = QFontMetrics(font)
    widths = {c: fm.horizontalAdvance(c) for c in PROBE}
    em = 14 * app.primaryScreen().logicalDotsPerInchY() / 72
    # Each character is a box of about 1 em: else this process has fonts, and the test would
    # not be as strict as the Windows runner.
    if len(set(widths.values())) != 1 or min(widths.values()) < 0.98 * em:
        print(f"NOT WITHOUT FONTS: widths {widths}, em {em:.1f}")
        return 2
    with UiRig(folder) as rig:
        empty = assert_fits_the_screen(rig.window)
        fill_with_long_texts(rig)
        filled = assert_fits_the_screen(rig.window)
        # The widest numbers of the disk badge (review F3: 12000 GB gave five digits).
        for free_gb in (999.0, 12000.0, 102297.0, 150000.0):
            rig.emit(DiskStatusEvent(2, free_gb, "ok", True, "free space"))
            filled = filled.expandedTo(assert_fits_the_screen(rig.window))
    print(
        f"FITS: empty {empty.width()} x {empty.height()}, long texts {filled.width()} x "
        f"{filled.height()}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))
