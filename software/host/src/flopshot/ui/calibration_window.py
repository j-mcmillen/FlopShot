"""Camera and session calibration dialog (V3-T1, V3-T2, V3-T5, V3-T7, V3-T10).

The camera calibration tab uses the ChArUco tool of task V3-T1 (issue #75;
software/docs/calibration.md): it calculates the calibration from a folder of picture pairs
(``flopshot-calibrate capture`` makes such a folder) in a worker thread, shows the result
(quality numbers, reasons, optics state, identifier), and keeps a result that is not refused in
the calibration store as the active camera calibration.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from flopshot.calibration.store import (
    get_active_calibration_result,
    list_camera_calibrations,
    save_camera_calibration,
    set_active_camera_calibration,
)
from flopshot.core import commands as cmd
from flopshot.ui import style
from flopshot.ui.bridge import AppProxy
from flopshot.ui.browser_jobs import JobRunner

_DIALOG: CalibrationWindow | None = None

#: The job lane of the camera calibration (one job at a time).
CAMERA_LANE = "files"


@dataclasses.dataclass(frozen=True, slots=True)
class FolderSolve:
    """The result of ``solve_picture_folder``: the calibration, the file in the folder, and
    the file in the store (None: not kept, because the calibration is refused)."""

    result: Any
    file: Path
    stored: Path | None


def solve_picture_folder(
    folder: Path,
    *,
    board_file: Path | None = None,
    square_mm: float = 0.0,
    marker_mm: float = 0.0,
    optics: Any = None,
    jackknife: bool = True,
    calibration_root: Path | None = None,
) -> FolderSolve:
    """The camera calibration of a folder of pictures, as ``flopshot-calibrate solve FOLDER
    --store`` (a plain function for a worker thread: no Qt).

    The board: ``board_file``, else the board of ``capture.json`` of the folder, else the board
    of the tool; ``square_mm`` and ``marker_mm`` (when > 0) replace its sizes (the measured
    sizes of the printed board). The rotation of each camera: ``capture.json``, else 0. Writes
    ``camera_calibration.json`` into the folder, and keeps a result that is not refused in the
    store as the active camera calibration. Raises ValueError for a folder that is not valid.
    """
    from flopshot.calibration.board import DEFAULT_BOARD, BoardSpec, read_board
    from flopshot.calibration.capture import read_capture_info, read_folder
    from flopshot.calibration.result import Optics, write_calibration
    from flopshot.calibration.solve import calibrate_images

    folder = Path(folder)
    if not folder.is_dir():
        raise ValueError(f"{folder} is not a folder")
    info = read_capture_info(folder)
    if board_file is not None:
        spec = read_board(board_file)
    elif "board" in info:
        spec = BoardSpec.from_json(info["board"])
    else:
        spec = DEFAULT_BOARD
    changes: dict[str, float] = {}
    if square_mm > 0:
        changes["square_m"] = square_mm / 1000.0
    if marker_mm > 0:
        changes["marker_m"] = marker_mm / 1000.0
    if changes:
        spec = dataclasses.replace(spec, **changes)
    rotation = {c: int(dict(info.get("rotation") or {}).get(c, 0)) for c in ("a", "b")}
    images = read_folder(folder)
    if not images:
        raise ValueError(f"no pictures in {folder} (file names <name>_a.png and <name>_b.png)")
    capture = {
        k: info[k] for k in ("camera_mode", "camera_settings", "note", "created_utc") if k in info
    }
    capture["folder_pictures"] = len(images)
    result = calibrate_images(
        images,
        spec,
        rotation=rotation,
        optics=optics if optics is not None else Optics(),
        capture=capture,
        jackknife=jackknife,
    )
    file = write_calibration(result, folder)
    stored = None if result.refused else save_camera_calibration(result, calibration_root)
    return FolderSolve(result.with_identifier(), file, stored)


def calibration_line(result: Any, active_id: str | None) -> str:
    """One line of the list of the stored camera calibrations."""
    st = result.stereo
    base = "-" if st is None else f"{st.baseline_m * 1000:.2f} mm"
    rms = ", ".join(f"{lens.rms_px:.3f}" for _, lens in sorted(result.cameras.items()))
    mark = " [ACTIVE]" if result.calibration_id == active_id else ""
    rot = "/".join(str(v) for _, v in sorted(result.rotation.items()))
    return (
        f"{result.calibration_id}{mark} | {result.status} | optics {result.optics.state} | "
        f"rotation {rot} | baseline {base} | rms ({rms}) px | {result.created_utc}"
    )


class CalibrationWindow(QDialog):
    """Non-modal dialog for camera calibration management and session fixture calibration."""

    def __init__(
        self,
        proxy: AppProxy,
        *,
        calibration_root: Path | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.proxy = proxy
        self.calibration_root = calibration_root
        self.jobs = JobRunner(self)
        self.setWindowTitle("FlopShot Calibration")
        self.resize(640, 520)

        root_layout = QVBoxLayout(self)
        self.tabs = QTabWidget()
        root_layout.addWidget(self.tabs, 1)

        self.camera_tab = self._build_camera_tab()
        self.session_tab = self._build_session_tab()
        self.tabs.addTab(self.session_tab, "Session calibration")
        self.tabs.addTab(self.camera_tab, "Camera calibration")

        close_row = QHBoxLayout()
        close_row.addStretch(1)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.close)
        close_row.addWidget(close_btn)
        root_layout.addLayout(close_row)

        self.proxy.events.calibration_status.connect(self.on_calibration_status)
        self.refresh_camera_list()
        self.on_calibration_status(self.proxy.calibration_status)

    # ------------------------------------------------------------------ tabs

    def _build_camera_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)

        self.cam_active_label = QLabel()
        self.cam_active_label.setWordWrap(True)
        layout.addWidget(self.cam_active_label)

        box_list = QGroupBox("Stored camera calibrations")
        bl = QVBoxLayout(box_list)
        self.cam_list = QListWidget()
        bl.addWidget(self.cam_list)
        row_btn = QHBoxLayout()
        self.activate_btn = QPushButton("Set active")
        self.activate_btn.clicked.connect(self.activate_selected_camera_calibration)
        refresh_btn = QPushButton("Refresh")
        refresh_btn.clicked.connect(self.refresh_camera_list)
        row_btn.addWidget(self.activate_btn)
        row_btn.addWidget(refresh_btn)
        row_btn.addStretch(1)
        bl.addLayout(row_btn)
        layout.addWidget(box_list)

        box_run = QGroupBox("Calculate from a folder of ChArUco picture pairs")
        form = QFormLayout(box_run)
        dir_row = QHBoxLayout()
        self.pair_dir_edit = QLineEdit()
        self.pair_dir_edit.setPlaceholderText("folder of flopshot-calibrate capture")
        browse_btn = QPushButton("Browse...")
        browse_btn.clicked.connect(self._browse_pair_dir)
        dir_row.addWidget(self.pair_dir_edit, 1)
        dir_row.addWidget(browse_btn)
        form.addRow("Pictures folder:", dir_row)

        board_row = QHBoxLayout()
        self.board_edit = QLineEdit()
        self.board_edit.setPlaceholderText("board.json (empty: the board of the folder)")
        board_btn = QPushButton("Browse...")
        board_btn.clicked.connect(self._browse_board)
        board_row.addWidget(self.board_edit, 1)
        board_row.addWidget(board_btn)
        form.addRow("Board:", board_row)

        self.square_spin = QDoubleSpinBox()
        self.square_spin.setRange(0.0, 200.0)
        self.square_spin.setDecimals(3)
        self.square_spin.setSpecialValueText("as the board")
        self.marker_spin = QDoubleSpinBox()
        self.marker_spin.setRange(0.0, 200.0)
        self.marker_spin.setDecimals(3)
        self.marker_spin.setSpecialValueText("as the board")
        form.addRow("Measured square (mm):", self.square_spin)
        form.addRow("Measured marker (mm):", self.marker_spin)

        self.optics_combo = QComboBox()
        self.optics_combo.addItem("Provisional (no IR filters or focus not locked)", "provisional")
        self.optics_combo.addItem("Final (IR filters installed, focus locked)", "final")
        self.filters_check = QCheckBox("IR filters installed")
        self.focus_check = QCheckBox("Focus locked")
        form.addRow("Optics:", self.optics_combo)
        form.addRow("", self.filters_check)
        form.addRow("", self.focus_check)
        self.uncertainty_check = QCheckBox("Calculate the uncertainty (slower)")
        self.uncertainty_check.setChecked(True)
        form.addRow("", self.uncertainty_check)

        self.run_cam_btn = QPushButton("Calculate and keep")
        self.run_cam_btn.clicked.connect(self.run_camera_calibration_from_dir)
        form.addRow(self.run_cam_btn)

        self.cam_result_label = QLabel()
        self.cam_result_label.setWordWrap(True)
        form.addRow("Result:", self.cam_result_label)
        self.cam_report = QPlainTextEdit()
        self.cam_report.setReadOnly(True)
        self.cam_report.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        form.addRow(self.cam_report)
        layout.addWidget(box_run)
        return tab

    def _build_session_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)

        notice = QLabel(
            "1. Put the 4-ball calibration fixture on the mat within 0.50 m to 0.70 m, "
            "pointed along the target line.\n"
            "2. Check if you made the mat level with the fixture spirit level.\n"
            "3. Safety (docs/safety.md): keep hands and eyes clear of the strobe emitters "
            "during normal illumination frames."
        )
        notice.setWordWrap(True)
        layout.addWidget(notice)

        form = QFormLayout()
        self.level_combo = QComboBox()
        self.level_combo.addItem("Mat not adjusted (mat)", "mat")
        self.level_combo.addItem("Mat levelled with spirit level", "spirit_level_adjusted")
        form.addRow("Level reference:", self.level_combo)
        layout.addLayout(form)

        btn_row = QHBoxLayout()
        self.lock_gate_btn = QPushButton("Lock ball gate (fixture on mat)")
        self.lock_gate_btn.clicked.connect(
            lambda: self.proxy.command(cmd.SetSessionCalibrationState(True))
        )
        self.run_sess_btn = QPushButton("Run session calibration")
        self.run_sess_btn.clicked.connect(self.run_session_calibration)
        self.unlock_gate_btn = QPushButton("Leave calibration state")
        self.unlock_gate_btn.clicked.connect(
            lambda: self.proxy.command(cmd.SetSessionCalibrationState(False))
        )
        btn_row.addWidget(self.lock_gate_btn)
        btn_row.addWidget(self.run_sess_btn)
        btn_row.addWidget(self.unlock_gate_btn)
        layout.addLayout(btn_row)

        box_status = QGroupBox("Session calibration and movement status")
        sl = QFormLayout(box_status)
        self.sess_status_label = QLabel("-")
        self.sess_id_label = QLabel("-")
        self.sess_metrics_label = QLabel("-")
        self.sess_reasons_label = QLabel("-")
        self.sess_reasons_label.setWordWrap(True)
        self.sess_gate_label = QLabel("-")
        self.sess_movement_label = QLabel("-")
        sl.addRow("Status:", self.sess_status_label)
        sl.addRow("Calibration ID:", self.sess_id_label)
        sl.addRow("Aim / level / distance:", self.sess_metrics_label)
        sl.addRow("Checks / notes:", self.sess_reasons_label)
        sl.addRow("Ball gate state:", self.sess_gate_label)
        sl.addRow("Background movement:", self.sess_movement_label)
        layout.addWidget(box_status)
        layout.addStretch(1)
        return tab

    # ------------------------------------------------------------------ actions

    def refresh_camera_list(self) -> None:
        self.cam_list.clear()
        try:
            active = get_active_calibration_result(self.calibration_root)
        except (OSError, ValueError) as exc:
            active = None
            self.cam_active_label.setText(f"The active camera calibration cannot be read: {exc}")
            self.cam_active_label.setStyleSheet(f"color: {style.FAIL}; font-weight: bold;")
        else:
            if active is None:
                self.cam_active_label.setText(
                    "No camera calibration exists. Calculate one from a folder of pictures below."
                )
                self.cam_active_label.setStyleSheet(f"color: {style.WARNING}; font-weight: bold;")
            else:
                text = f"Active camera calibration: {active.calibration_id} ({active.status}, "
                text += f"optics {active.optics.state})"
                if active.optics.state == "provisional":
                    text += ". Provisional: calibrate again with the IR filters and locked focus."
                self.cam_active_label.setText(text)
                color = style.OK if active.optics.state == "final" else style.WARNING
                self.cam_active_label.setStyleSheet(f"color: {color}; font-weight: bold;")
        active_id = None if active is None else active.calibration_id
        for result in list_camera_calibrations(self.calibration_root):
            item = QListWidgetItem(calibration_line(result, active_id))
            item.setData(1000, result.calibration_id)
            self.cam_list.addItem(item)

    def activate_selected_camera_calibration(self) -> None:
        item = self.cam_list.currentItem()
        if item is None:
            return
        cid = str(item.data(1000))
        try:
            set_active_camera_calibration(cid, self.calibration_root)
        except (OSError, ValueError) as exc:
            self.cam_result_label.setText(f"{cid} cannot be made active: {exc}")
            return
        self.refresh_camera_list()
        if self.proxy.running:
            self.proxy.command(cmd.ReloadCameraCalibration(cid))

    def _browse_pair_dir(self) -> None:
        picked = QFileDialog.getExistingDirectory(self, "Select the folder of the pictures")
        if picked:
            self.pair_dir_edit.setText(picked)

    def _browse_board(self) -> None:
        picked, _ = QFileDialog.getOpenFileName(
            self, "Select board.json", "", "Board (board.json *.json)"
        )
        if picked:
            self.board_edit.setText(picked)

    def run_camera_calibration_from_dir(self) -> None:
        """Start the calculation in the worker (the GUI thread does not wait)."""
        from flopshot.calibration.result import Optics

        folder_text = self.pair_dir_edit.text().strip()
        if not folder_text:
            self.cam_result_label.setText("Select the folder of the pictures.")
            return
        folder = Path(folder_text)
        if not folder.is_dir():
            self.cam_result_label.setText(f"Folder not found: {folder}")
            return
        state = str(self.optics_combo.currentData())
        filters, focus = self.filters_check.isChecked(), self.focus_check.isChecked()
        if state == "final" and not (filters and focus):
            self.cam_result_label.setText(
                "A final calibration needs the IR filters installed and the focus locked."
            )
            return
        note = ", ".join(
            [
                "filters installed" if filters else "no IR filters",
                "focus locked" if focus else "focus not locked",
            ]
        )
        board_text = self.board_edit.text().strip()
        kwargs: dict[str, Any] = {
            "board_file": Path(board_text) if board_text else None,
            "square_mm": float(self.square_spin.value()),
            "marker_mm": float(self.marker_spin.value()),
            "optics": Optics(state, note),
            "jackknife": self.uncertainty_check.isChecked(),
            "calibration_root": self.calibration_root,
        }
        self.run_cam_btn.setEnabled(False)
        self.cam_result_label.setText("Calculating...")
        self.cam_report.setPlainText("")
        self.jobs.submit(
            CAMERA_LANE,
            lambda: solve_picture_folder(folder, **kwargs),
            self._camera_calibration_done,
            self._camera_calibration_failed,
        )

    def _camera_calibration_done(self, done: FolderSolve) -> None:
        from flopshot.calibration.cli import report_text

        self.run_cam_btn.setEnabled(True)
        result = done.result
        self.cam_report.setPlainText(report_text(result) + f"\nfile: {done.file}")
        if done.stored is None:
            self.cam_result_label.setText(
                f"REFUSED: {result.calibration_id} is not kept and not used. "
                + "; ".join(r.text for r in result.refusals())
            )
            self.cam_result_label.setStyleSheet(f"color: {style.FAIL};")
            return
        self.cam_result_label.setText(
            f"{result.status.upper()}: {result.calibration_id} (optics {result.optics.state}) "
            "is kept and is the active camera calibration."
        )
        self.cam_result_label.setStyleSheet(
            f"color: {style.OK if result.status == 'ok' else style.WARNING};"
        )
        self.refresh_camera_list()
        if self.proxy.running:
            self.proxy.command(cmd.ReloadCameraCalibration(result.calibration_id))

    def _camera_calibration_failed(self, exc: BaseException) -> None:
        self.run_cam_btn.setEnabled(True)
        self.cam_result_label.setText(f"The calculation stopped: {exc}")
        self.cam_result_label.setStyleSheet(f"color: {style.FAIL};")

    def run_session_calibration(self) -> None:
        if not self.proxy.running:
            self.sess_reasons_label.setText("Start a session first to run session calibration.")
            return
        lvl = str(self.level_combo.currentData())
        self.proxy.command(cmd.RunSessionCalibration(level_reference=lvl))

    def on_calibration_status(self, event: Any) -> None:
        running = self.proxy.running
        self.lock_gate_btn.setEnabled(running)
        self.run_sess_btn.setEnabled(running)
        self.unlock_gate_btn.setEnabled(running)
        if event is None:
            self.sess_status_label.setText("Not run")
            self.sess_id_label.setText("-")
            self.sess_metrics_label.setText("-")
            self.sess_reasons_label.setText("-")
            self.sess_gate_label.setText("Unlocked")
            self.sess_movement_label.setText("not_run")
            return
        self.sess_status_label.setText(str(event.status or "not run"))
        self.sess_id_label.setText(str(event.session_calibration_id or "-"))
        if event.distance_m is not None:
            aim_txt = f"{event.aim_sigma_deg:.3f}" if event.aim_sigma_deg is not None else "-"
            lvl_txt = f"{event.level_sigma_deg:.3f}" if event.level_sigma_deg is not None else "-"
            self.sess_metrics_label.setText(
                f"dist={event.distance_m:.3f} m | aim_sigma={aim_txt} deg | lvl_sigma={lvl_txt} deg"
            )
        else:
            self.sess_metrics_label.setText("-")
        self.sess_reasons_label.setText(
            ", ".join(event.reasons) if event.reasons else (event.text or "-")
        )
        self.sess_gate_label.setText(
            "Locked (session calibration state)" if event.session_cal_active else "Normal"
        )
        mv = str(event.movement)
        self.sess_movement_label.setText(mv)
        if mv == "moved":
            self.sess_movement_label.setStyleSheet(f"color: {style.FAIL}; font-weight: bold;")
        elif mv == "not_moved":
            self.sess_movement_label.setStyleSheet(f"color: {style.OK}; font-weight: bold;")
        else:
            self.sess_movement_label.setStyleSheet("")


def open_calibration(parent: QWidget | None, proxy: AppProxy) -> CalibrationWindow:
    global _DIALOG
    if _DIALOG is None or not _DIALOG.isVisible():
        _DIALOG = CalibrationWindow(proxy, parent=parent)
    _DIALOG.show()
    _DIALOG.raise_()
    _DIALOG.activateWindow()
    return _DIALOG
