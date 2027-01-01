"""Child process of test_the_pages_fit_with_letters_of_one_em (test_ui_camera_step): the step pages
with letters of 1 em, as ``fit_without_fonts.py``. Argument: a temporary folder."""

from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_ui_board_live_view import (  # noqa: E402
    assert_the_live_view_shows_without_a_scroll,
    assert_the_mode_shows_beside_continue,
)
from test_ui_calibration_step import (  # noqa: E402
    assert_the_calibration_page_is_complete,
    assert_the_results_show_without_a_scroll,
)
from test_ui_camera_step import assert_the_step_pages_fit  # noqa: E402
from test_ui_focus_step import assert_the_focus_page_is_complete  # noqa: E402
from test_ui_session_step import assert_the_session_page_fits  # noqa: E402
from test_ui_tee_step import assert_the_tee_page_is_complete  # noqa: E402
from ui_rig import UiRig, font_boxes  # noqa: E402

from flopshot.calibration.board import DEFAULT_BOARD, write_board  # noqa: E402
from flopshot.ui.board_settings import BoardValues, save_board_values  # noqa: E402


def main(folder: Path) -> int:
    boxes, widths, em = font_boxes()
    if not boxes:
        print(f"NOT WITHOUT FONTS: widths {widths}, em {em:.1f}")
        return 2
    with UiRig(folder) as rig:
        assert_the_step_pages_fit(rig)
        rig.window.settings_page.discard()
    second = folder / "tee"
    second.mkdir()
    with UiRig(second) as rig:
        assert_the_tee_page_is_complete(rig)
        rig.window.tee_page.discard()
    third = folder / "focus"
    third.mkdir()
    write_board(DEFAULT_BOARD, third)
    with UiRig(third) as rig:
        save_board_values(rig.store, BoardValues(str(third / "board.json")))
        assert_the_focus_page_is_complete(rig)
    with UiRig(folder / "calibration") as rig:
        rig.window.calibration_page.values.board_edit.setText(str(third / "board.json"))
        rig.window.calibration_page.values.commit()
        assert_the_calibration_page_is_complete(rig)
        assert_the_results_show_without_a_scroll(rig)
        assert_the_live_view_shows_without_a_scroll(rig)
        assert_the_mode_shows_beside_continue(rig)
    with UiRig(folder / "session") as rig:
        assert_the_session_page_fits(rig)
    return 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))
