# -*- coding: utf-8 -*-
"""
ecg.qt.widgets.context_strip
----------------------------
The context line under the header, as the Tk interface's strip: what the
results on screen rest on (analyzed or not, the analysis window, peaks, RR
bounds, RR excluded, artifact correction, QTc) and when they were computed.
The fields come from ecg.app.context_fields.

One thin line of small text, read only: the analysis window is edited on
the Signal page (its entries, Apply, Full), so the charts keep their room.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6 import QtWidgets

from ecg.app.context_fields import TONE_HEAD, TONE_MUTED, TONE_WARN, context_fields, times_text

if TYPE_CHECKING:
    from ecg.qt.main_window import MainWindow

FIELDS = ("head", "window", "beats", "rr", "excluded", "artifact", "qtc")
HEIGHT_PX = 28


class ContextStrip(QtWidgets.QFrame):
    def __init__(self, window: "MainWindow") -> None:
        super().__init__(window, objectName="Strip")
        self.win = window
        self.setFixedHeight(HEIGHT_PX)
        row = QtWidgets.QHBoxLayout(self)
        row.setContentsMargins(18, 0, 18, 0)
        row.setSpacing(16)
        self.labels: "dict[str, QtWidgets.QLabel]" = {}
        for key in FIELDS:
            lbl = QtWidgets.QLabel("")
            lbl.setProperty("role", "strip")
            self.labels[key] = lbl
            row.addWidget(lbl)
        row.addStretch(1)
        self.lbl_times = QtWidgets.QLabel("")
        self.lbl_times.setProperty("role", "strip")
        row.addWidget(self.lbl_times)
        self._cache: tuple = ()

    def refresh(self) -> None:
        """The fields from the current state (cheap: the metric tables are
        rebuilt only when the results, the artifact report or the peaks
        change)."""
        from ecg.core.metric_table import build_metric_table
        from ecg.qt import theme
        w = self.win
        host, a, sig = w.figures, w.recording.analysis, w.recording.signal
        r, rep, rp = a.results, a.artifact_report, w.recording.detection.rpeaks_ok
        if not self._cache or self._cache[0] is not r or self._cache[1] is not rep \
                or self._cache[2] is not rp:
            table = build_metric_table(r, asymmetry=None) if r is not None else None
            art = build_metric_table(
                None, artifact_report=host.analysis_ctrl.current_artifact_report())
            self._cache = (r, rep, rp, table, art)
        table, art = self._cache[3], self._cache[4]
        ctrl = host.plot_ctrl
        peaks = host._windowed_peaks()
        analysed = ctrl._report_window() if r is not None else (a.t_start, a.t_end)
        fields = context_fields(
            r, table, art, has_signal=sig.filtered is not None or sig.raw is not None,
            n_peaks=len(peaks) if peaks is not None else None, window=analysed,
            signal_end_s=ctrl._signal_end_s(),
            current_rr=host.analysis_ctrl.hrv_rr_bounds(quiet=True),
            qtc_formula=host._qtc_formula(), noisy=bool(getattr(a, "noise_regions", None)))
        p = theme.current()
        shown = set()
        for f in fields:
            lbl = self.labels.get(f.key)
            if lbl is None:
                continue
            shown.add(f.key)
            color = {TONE_HEAD: p.ACCENT_TEXT, TONE_WARN: p.WARN_TEXT,
                     TONE_MUTED: p.MUTED}.get(f.tone, p.MUTED)
            weight = "600" if f.tone == TONE_HEAD else "normal"
            style = f"color: {color}; font-weight: {weight};"
            if lbl.text() != f.text:
                lbl.setText(f.text)
            if lbl.styleSheet() != style:
                lbl.setStyleSheet(style)
            lbl.show()
        for key, lbl in self.labels.items():
            if key not in shown:
                lbl.hide()
        times = times_text(host.ui.computed_at, host.ui.peaks_edited_at)
        if self.lbl_times.text() != times:
            self.lbl_times.setText(times)
