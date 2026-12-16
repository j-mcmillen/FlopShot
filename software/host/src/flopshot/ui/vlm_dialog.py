"""The dialog before a VLM batch run (task V10-T2, issue #112).

The dialog shows the settings of the VLM labeller (on or off, backend, model, timeout) and the
message that the images go out of the computer (``vlm_batch.consent_text``). The run starts
only when the person switches the labeller on and clicks "Send the images". The dialog shows
at each run. It has no field for an API key: the keys stay in the environment.
"""

from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QVBoxLayout,
    QWidget,
)

from flopshot.labelling import vlm_batch
from flopshot.vlm.factory import BACKENDS, VlmSettings

TITLE = "VLM labels: the images go out of this computer"
RUN_TEXT = "Send the images"


class VlmRunDialog(QDialog):
    def __init__(self, settings: VlmSettings, records: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(TITLE)
        self.records = records
        layout = QVBoxLayout(self)
        self.message = QLabel()
        self.message.setWordWrap(True)
        self.message.setMinimumWidth(460)
        layout.addWidget(self.message)
        form = QFormLayout()
        self.enabled = QCheckBox("Use the VLM labeller (off by default)")
        self.enabled.setChecked(bool(settings.enabled))
        form.addRow(self.enabled)
        self.backend = QComboBox()
        for name in BACKENDS:
            self.backend.addItem(f"{name}: {vlm_batch.SERVICES.get(name, name)}", name)
        index = self.backend.findData(settings.backend)
        self.backend.setCurrentIndex(max(0, index))
        form.addRow("Backend", self.backend)
        self.model = QLineEdit(settings.model or "")
        form.addRow("Model", self.model)
        self.timeout = QDoubleSpinBox()
        self.timeout.setRange(vlm_batch.MIN_TIMEOUT_S, vlm_batch.MAX_TIMEOUT_S)
        self.timeout.setDecimals(0)
        self.timeout.setSuffix(" s")
        self.timeout.setValue(vlm_batch.clamp_timeout(float(settings.timeout_s)))
        form.addRow("Timeout of one frame", self.timeout)
        layout.addLayout(form)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.run_button = self.buttons.addButton(RUN_TEXT, QDialogButtonBox.ButtonRole.AcceptRole)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self.enabled.toggled.connect(lambda *_: self._update())
        self.backend.currentIndexChanged.connect(lambda *_: self._update())
        self.model.textChanged.connect(lambda *_: self._update())
        self._update()

    def settings(self) -> VlmSettings:
        return VlmSettings(
            enabled=self.enabled.isChecked(),
            backend=str(self.backend.currentData()),
            model=self.model.text().strip() or None,
            timeout_s=float(self.timeout.value()),
        )

    def _update(self) -> None:
        settings = self.settings()
        self.model.setPlaceholderText(vlm_batch.model_name(VlmSettings(backend=settings.backend)))
        self.message.setText(vlm_batch.consent_text(settings, self.records))
        self.run_button.setEnabled(settings.enabled)


def ask_vlm_run(parent: QWidget | None, settings: VlmSettings, records: int) -> VlmSettings | None:
    """Show the dialog. The settings of the person, or None (cancelled)."""
    dialog = VlmRunDialog(settings, records, parent)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None
    out = dialog.settings()
    return out if out.enabled else None
