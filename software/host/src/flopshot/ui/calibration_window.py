"""Camera and session calibration dialog (V3-T1, V3-T2, V3-T5, V3-T7, V3-T10)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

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
    QPushButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from flopshot.calibration.camera import (
    ChessboardTarget,
    CircleGridTarget,
    TargetSpec,
    calibrate_stereo_cameras,
)
from flopshot.calibration.cli import _load_pairs_from_dir
from flopshot.calibration.store import (
    allocate_calibration_id,
    get_active_camera_calibration,
    list_camera_calibrations,
    save_camera_calibration,
    set_active_camera_calibration,
)
from flopshot.core import commands as cmd
from flopshot.ui import style
from flopshot.ui.bridge import AppProxy

_DIALOG: CalibrationWindow | None = None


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

        box_run = QGroupBox("Calibrate from stereo target image pairs")
        form = QFormLayout(box_run)
        dir_row = QHBoxLayout()
        self.pair_dir_edit = QLineEdit()
        browse_btn = QPushButton("Browse...")
        browse_btn.clicked.connect(self._browse_pair_dir)
        dir_row.addWidget(self.pair_dir_edit, 1)
        dir_row.addWidget(browse_btn)
        form.addRow("Pairs folder:", dir_row)

        self.target_combo = QComboBox()
        self.target_combo.addItems(["chessboard", "circle_grid"])
        form.addRow("Target type:", self.target_combo)

        self.cols_spin = QSpinBox()
        self.cols_spin.setRange(3, 30)
        self.cols_spin.setValue(8)
        self.rows_spin = QSpinBox()
        self.rows_spin.setRange(3, 30)
        self.rows_spin.setValue(5)
        self.size_spin = QDoubleSpinBox()
        self.size_spin.setRange(5.0, 200.0)
        self.size_spin.setValue(25.0)
        self.asym_check = QCheckBox("Asymmetric circle grid")
        form.addRow("Inner cols:", self.cols_spin)
        form.addRow("Inner rows:", self.rows_spin)
        form.addRow("Spacing (mm):", self.size_spin)
        form.addRow("", self.asym_check)

        self.run_cam_btn = QPushButton("Calibrate and save")
        self.run_cam_btn.clicked.connect(self.run_camera_calibration_from_dir)
        form.addRow(self.run_cam_btn)

        self.cam_result_label = QLabel()
        self.cam_result_label.setWordWrap(True)
        form.addRow("Result:", self.cam_result_label)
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
        active = get_active_camera_calibration(self.calibration_root)
        cals = list_camera_calibrations(self.calibration_root)
        if active is None:
            self.cam_active_label.setText(
                "No camera calibration exists. Calibrate from target image pairs below."
            )
            self.cam_active_label.setStyleSheet(f"color: {style.WARNING}; font-weight: bold;")
        else:
            b = float(sum(x * x for x in active.t_unit_cam_b) ** 0.5)
            self.cam_active_label.setText(
                f"Active camera calibration: {active.calibration_id} (baseline {b:.4f} m)"
            )
            self.cam_active_label.setStyleSheet(f"color: {style.OK}; font-weight: bold;")
        for cal in cals:
            b = float(sum(x * x for x in cal.t_unit_cam_b) ** 0.5)
            ra = cal.rms_px.get("a", 0.0)
            rb = cal.rms_px.get("b", 0.0)
            mark = " [ACTIVE]" if active and cal.calibration_id == active.calibration_id else ""
            item = QListWidgetItem(
                f"{cal.calibration_id}{mark} | baseline={b:.4f} m | rms=({ra:.3f}, {rb:.3f}) px"
            )
            item.setData(1000, cal.calibration_id)
            self.cam_list.addItem(item)

    def activate_selected_camera_calibration(self) -> None:
        item = self.cam_list.currentItem()
        if item is None:
            return
        cid = str(item.data(1000))
        set_active_camera_calibration(cid, self.calibration_root)
        self.refresh_camera_list()
        if self.proxy.running:
            self.proxy.command(cmd.ReloadCameraCalibration(cid))

    def _browse_pair_dir(self) -> None:
        picked = QFileDialog.getExistingDirectory(self, "Select stereo calibration pairs folder")
        if picked:
            self.pair_dir_edit.setText(picked)

    def run_camera_calibration_from_dir(self) -> None:
        folder_text = self.pair_dir_edit.text().strip()
        if not folder_text:
            self.cam_result_label.setText("Select a folder with cam_a_* and cam_b_* image pairs.")
            return
        folder = Path(folder_text)
        if not folder.is_dir():
            self.cam_result_label.setText(f"Folder not found: {folder}")
            return
        pairs = _load_pairs_from_dir(folder)
        if len(pairs) < 3:
            self.cam_result_label.setText(
                f"Found only {len(pairs)} matched stereo pairs; need at least 3."
            )
            return

        target: TargetSpec
        if self.target_combo.currentText() == "chessboard":
            target = ChessboardTarget(
                cols=int(self.cols_spin.value()),
                rows=int(self.rows_spin.value()),
                square_m=float(self.size_spin.value()) / 1000.0,
            )
        else:
            target = CircleGridTarget(
                cols=int(self.cols_spin.value()),
                rows=int(self.rows_spin.value()),
                spacing_m=float(self.size_spin.value()) / 1000.0,
                asymmetric=bool(self.asym_check.isChecked()),
            )
        cal_id = allocate_calibration_id(self.calibration_root)
        res = calibrate_stereo_cameras(pairs, target, calibration_id=cal_id)
        if not res.quality_ok:
            self.cam_result_label.setText(
                f"Refused insufficient calibration ({', '.join(res.quality_reasons)}): "
                f"rms_a={res.calibration.rms_px['a']:.3f} px, "
                f"rms_b={res.calibration.rms_px['b']:.3f} px, "
                f"stereo_rms={res.stereo_rms_px:.3f} px."
            )
            return
        save_camera_calibration(
            res.calibration, self.calibration_root, active=True, created_utc=res.created_utc
        )
        self.cam_result_label.setText(
            f"Saved & activated {res.calibration.calibration_id}: "
            f"pairs={res.pairs_used}/{res.pairs_total}, "
            f"rms=({res.calibration.rms_px['a']:.3f}, {res.calibration.rms_px['b']:.3f}) px, "
            f"epi={res.epipolar_rms_px:.3f} px, baseline={res.baseline_m:.4f} m."
        )
        self.refresh_camera_list()
        if self.proxy.running:
            self.proxy.command(cmd.ReloadCameraCalibration(res.calibration.calibration_id))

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
