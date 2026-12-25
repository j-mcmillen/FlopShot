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

from test_ui_main_window import (  # noqa: E402
    assert_fits_the_screen,
    fill_with_long_texts,
)
from test_ui_review_fix3 import assert_disk_badge_shows_whole_numbers  # noqa: E402
from ui_rig import UiRig, font_boxes  # noqa: E402


def main(folder: Path) -> int:
    boxes, widths, em = font_boxes()
    # Each character is a box of about 1 em: else this process has fonts, and the test would
    # not be as strict as the Windows runner.
    if not boxes:
        print(f"NOT WITHOUT FONTS: widths {widths}, em {em:.1f}")
        return 2
    with UiRig(folder) as rig:
        empty = assert_fits_the_screen(rig.window)
        fill_with_long_texts(rig)
        filled = assert_fits_the_screen(rig.window)
        # The widest numbers of the disk badge (review F3: 12000 GB gave five digits): the
        # window fits, and the badge never shows a part of its number.
        filled = filled.expandedTo(assert_disk_badge_shows_whole_numbers(rig))
        # The reference panel (issue #140): the window also fits while it shows, and the radar
        # plot keeps its minimum height.
        rig.window.open_reference_panel()
        panel = rig.window.reference_panel
        panel.set_status("a long text of the panel " * 10, "warning")
        assert panel.isVisible() and panel.fields.edits
        shown = assert_fits_the_screen(rig.window)
        assert rig.window.radar_plot.height() >= rig.window.radar_plot.minimumHeight() == 92
    print(
        f"FITS: empty {empty.width()} x {empty.height()}, long texts {filled.width()} x "
        f"{filled.height()}, reference panel {shown.width()} x {shown.height()}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))
