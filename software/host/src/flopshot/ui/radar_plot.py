"""The radar plot of the last record (design 10.1, issue #33), with pyqtgraph.

Top: channel Q and channel I. Bottom: the detector value of each 5 ms block. The x axis is
in milliseconds from the trigger of the shot (from the key press of a missed shot). Vertical
lines: the trigger, the radar detection, the impact (microphone), the camera triggers and
the flashes.

``radar_series`` (no Qt) gets the data from a record; ``RadarPlot`` draws it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget

from flopshot.ui.last_shot import DIM_OPACITY, PREVIOUS_TEXT

#: The detector block of the firmware (controller link 7.5): 5 ms.
DET_BLOCK_US = 5000

MARKER_COLOURS = {
    "trigger": "#ffffff",
    "radar detection": "#35c4ff",
    "impact (mic)": "#ffd23f",
    "camera trigger": "#d070ff",
    "flash": "#ff8c1a",
    "key press": "#ffffff",
    "mic event": "#ffd23f",
    "ignored trigger": "#9aa0a6",
}


@dataclass
class RadarSeries:
    t_ms: np.ndarray | None = None
    q: np.ndarray | None = None
    i: np.ndarray | None = None
    det_t_ms: np.ndarray | None = None
    det: np.ndarray | None = None
    markers: list[tuple[str, float]] = field(default_factory=list)  # (name, ms)
    zero: str = "trigger"
    text: str = ""

    @property
    def has_radar(self) -> bool:
        return self.t_ms is not None and len(self.t_ms) > 0


def _ms(us: Any, zero_us: int) -> float | None:
    if isinstance(us, bool) or not isinstance(us, int | float):
        return None
    return (float(us) - zero_us) / 1000.0


def _samples(radar: Any, zero_us: int) -> tuple[np.ndarray, np.ndarray, np.ndarray] | None:
    samples = getattr(radar, "samples", None)
    if samples is None or radar.fs in (None, 0) or radar.first_us is None:
        return None
    array = np.asarray(samples)
    if array.ndim != 2 or array.shape[1] < 2 or array.shape[0] == 0:
        return None
    t_ms = (radar.first_us - zero_us) / 1000.0 + np.arange(array.shape[0]) * (1000.0 / radar.fs)
    return t_ms, array[:, 0].astype(np.float64), array[:, 1].astype(np.float64)


def _detector(values: Any, first_us: Any, block_us: int, zero_us: int) -> tuple[Any, Any]:
    if values is None or first_us is None:
        return None, None
    det = np.asarray(values, dtype=np.float64)
    if det.ndim != 1 or det.size == 0:
        return None, None
    centre = first_us + block_us / 2.0
    return (centre - zero_us) / 1000.0 + np.arange(det.size) * (block_us / 1000.0), det


def radar_series(record: Any) -> RadarSeries:
    """The data of the radar plot of a shot record or a missed-shot record."""
    series = RadarSeries()
    radar = getattr(record, "radar", None)
    if getattr(record, "kind", None) == "missed":
        dump = getattr(record, "dump_record", None) or {}
        zero = dump.get("cmd_us")
        if not isinstance(zero, int):
            zero = getattr(radar, "first_us", None) or 0
            series.zero = "first sample"
        else:
            series.zero = "key press"
            series.markers.append(("key press", 0.0))
        for us in dump.get("mic_us") or []:
            t = _ms(us, zero)
            if t is not None:
                series.markers.append(("mic event", t))
        for ignored in dump.get("ignored") or []:
            t = _ms(ignored.get("us") if isinstance(ignored, dict) else None, zero)
            if t is not None:
                series.markers.append(("ignored trigger", t))
        detector = getattr(record, "detector", None)
        if detector is not None:
            series.det_t_ms, series.det = _detector(
                detector.values, detector.first_us, detector.block_us or DET_BLOCK_US, zero
            )
    else:
        rec = getattr(record, "controller_record", None) or {}
        zero = rec.get("trigger_us")
        if not isinstance(zero, int):
            zero = getattr(radar, "first_us", None) or 0
            series.zero = "first sample"
        else:
            series.markers.append(("trigger", 0.0))
        for name, key in (("radar detection", "radar_us"), ("impact (mic)", "mic_us")):
            t = _ms(rec.get(key), zero)
            if t is not None:
                series.markers.append((name, t))
        cameras = rec.get("camera_trigger_us") or (
            [rec["camera_us"]] if rec.get("camera_us") is not None else []
        )
        for us in cameras:
            t = _ms(us, zero)
            if t is not None:
                series.markers.append(("camera trigger", t))
        for us in rec.get("flash_us") or []:
            t = _ms(us, zero)
            if t is not None:
                series.markers.append(("flash", t))
        if radar is not None:
            series.det_t_ms, series.det = _detector(
                radar.det, radar.det_first_us, DET_BLOCK_US, zero
            )
    data = None if radar is None else _samples(radar, zero)
    if data is not None:
        series.t_ms, series.q, series.i = data
    status = getattr(radar, "status", "none")
    if data is None and getattr(radar, "file", None) and radar.samples is None:
        series.text = f"{radar.file} is missing."
    elif data is None:
        series.text = f"No radar data (status {status})."
    elif status != "ok":
        series.text = f"Radar data {status}."
    # Only a missed-shot record has a file with the detector values.
    detector = getattr(record, "detector", None)
    if getattr(detector, "file", None) and detector.values is None:
        series.text = f"{series.text} {detector.file} is missing.".strip()
    return series


#: The space at the left and at the right of the title.
TITLE_MARGIN_PX = 24


class _Title(pg.LabelItem):
    """A title that does not make the plots wider than the widget: only its end is cut."""

    def updateMin(self) -> None:  # noqa: N802 (pyqtgraph name)
        super().updateMin()
        height = self.itemRect().height()
        self._sizeHint[Qt.SizeHint.MinimumSize] = self._sizeHint[Qt.SizeHint.PreferredSize] = (
            0,
            height,
        )
        self.setMinimumWidth(0)


class RadarPlot(pg.GraphicsLayoutWidget):
    """Q and I (top), the detector value (bottom), with the time markers."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setBackground("#101214")
        # The main window fits a 1366 x 768 screen, with the shot data panel (issue #576).
        self.setMinimumHeight(92)
        self.title = _Title("", justify="left")
        self.addItem(self.title, row=0, col=0)
        self.signal_plot = self.addPlot(row=1, col=0)
        self.det_plot = self.addPlot(row=2, col=0)
        self.det_plot.setXLink(self.signal_plot)
        self.ci.layout.setRowStretchFactor(1, 3)
        self.ci.layout.setRowStretchFactor(2, 2)
        self.signal_plot.setLabel("left", "Q, I")
        self.det_plot.setLabel("left", "detector")
        self.signal_plot.showGrid(x=True, y=True, alpha=0.2)
        self.det_plot.showGrid(x=True, y=True, alpha=0.2)
        for plot in (self.signal_plot, self.det_plot):
            plot.setDownsampling(auto=True, mode="peak")
            plot.setClipToView(True)
        self.legend = self.signal_plot.addLegend(offset=(8, 4))
        self.q_curve = self.signal_plot.plot(pen=pg.mkPen("#35c4ff", width=1), name="Q")
        self.i_curve = self.signal_plot.plot(pen=pg.mkPen("#ff5ad1", width=1), name="I")
        self.det_curve = self.det_plot.plot(
            pen=pg.mkPen("#ffd23f", width=2), symbol="o", symbolSize=4, symbolBrush="#ffd23f"
        )
        self._markers: list[Any] = []
        self.series: RadarSeries | None = None
        #: The number of the record in the title ("#0042"), or "", and the text after it.
        self._name = self._text = ""
        self.dimmed = False
        self.clear_plot("No record yet")

    def set_dimmed(self, dimmed: bool) -> None:
        """The main window: a newer shot is in work, and the plot is not the plot of it."""
        if dimmed != self.dimmed:
            self.dimmed = dimmed
            for item in (self.signal_plot, self.det_plot):
                item.setOpacity(DIM_OPACITY if dimmed else 1.0)
            self._show_title()

    def _show_title(self) -> None:
        mark = f" ({PREVIOUS_TEXT})" if self.dimmed and self._name else ""
        text = f"{self._name}{mark}  {self._text}".strip()
        # The title has the names of the markers. In a narrow plot (beside the club panel) it gets
        # smaller letters before its end is cut.
        size = self.title.item.font().pointSizeF()
        for percent in range(100, 65, -5):
            self.title.setText(text, size=f"{size * percent / 100:.2f}pt")
            if self.title.itemRect().width() <= self.width() - TITLE_MARGIN_PX:
                break

    def resizeEvent(self, event: Any) -> None:  # noqa: N802 (Qt name)
        super().resizeEvent(event)
        if event is not None and hasattr(self, "dimmed"):  # not during the start of the base class
            self._show_title()

    def clear_plot(self, text: str = "", name: str = "") -> None:
        self._name, self._text = name, text
        self.series = None
        self.q_curve.setData([], [])
        self.i_curve.setData([], [])
        self.det_curve.setData([], [])
        self._clear_markers()
        self._show_title()

    def _clear_markers(self) -> None:
        for plot, line in self._markers:
            plot.removeItem(line)
        self._markers = []

    def show_record(self, record: Any, record_name: str = "") -> RadarSeries:
        """``record_name``: the record number at the start of the title (the main window)."""
        series = radar_series(record)
        self.series = series
        self._clear_markers()
        if series.has_radar:
            self.q_curve.setData(series.t_ms, series.q)
            self.i_curve.setData(series.t_ms, series.i)
        else:
            self.q_curve.setData([], [])
            self.i_curve.setData([], [])
        if series.det is not None:
            self.det_curve.setData(series.det_t_ms, series.det)
        else:
            self.det_curve.setData([], [])
        seen: list[str] = []
        for name, t in series.markers:
            colour = MARKER_COLOURS.get(name, "#ffffff")
            dashed = name in ("flash", "ignored trigger", "mic event")
            for plot in (self.signal_plot, self.det_plot):
                pen = pg.mkPen(colour, width=1)
                if dashed:
                    pen.setStyle(Qt.PenStyle.DashLine)
                line = pg.InfiniteLine(pos=t, angle=90, pen=pen)
                line.setToolTip(f"{name}: {t:.3f} ms")
                plot.addItem(line)
                self._markers.append((plot, line))
            if name not in seen:
                seen.append(name)
        keys = "  ".join(
            f'<span style="color:{MARKER_COLOURS.get(n, "#fff")}">| {n}</span>' for n in seen
        )
        self.det_plot.setLabel("bottom", f"ms from the {series.zero}")
        self._name, self._text = record_name, f"{keys}  {series.text}".strip()
        self._show_title()
        self.signal_plot.enableAutoRange()
        self.det_plot.enableAutoRange()
        return series
