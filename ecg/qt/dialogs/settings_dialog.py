# -*- coding: utf-8 -*-
"""
ecg.qt.dialogs.settings_dialog
------------------------------
Settings of a recording: channel, sampling rate (when the file has none),
time crop, filters, RR bounds, polarity, artifact correction, automatic
epochs and the SG + Derivative options.

The fields are published on the window's FigureHost under the Tk
interface's widget names (ent_lp, sw_notch, ent_minrr...), so the
parameters are read by the same function as there:
FilterParams.from_widgets (ecg.core.models). Defaults are the Tk ones.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets

from ecg.core import chart_themes
from ecg.core.models import MouseECG
from ecg.qt import theme
from ecg.qt.figure_host import Field

if TYPE_CHECKING:
    from ecg.qt.main_window import MainWindow

CLEAN_METHODS = ("none", "neurokit", "pantompkins1985", "elgendi2010", "hamilton2002", "biosppy")


LABEL_WIDTH = 290      # one label column for every section, as one form
SWATCH_PX = 14         # one colour of a chart theme's preview


def theme_swatches(name: str) -> "list[str]":
    """The colours shown for chart theme *name*, in slot order; Classic's
    are the app's own (the light palette and the figures' accents)."""
    colors = chart_themes.swatches(name)
    if colors:
        return colors
    from ecg.app.theme import _EXTENDED_PALETTE_BASE as ext
    p = theme.LIGHT
    return [p.BLUE, p.ORANGE, p.GREEN, p.RED, p.plot_filtered, ext["TEAL"], ext["PINK"],
            ext["AMBER"]]


def swatch_icon(name: str) -> QtGui.QIcon:
    """A row of the theme's colours, for its entry in the list."""
    colors = theme_swatches(name)
    pm = QtGui.QPixmap(len(colors) * SWATCH_PX, SWATCH_PX)
    pm.fill(QtCore.Qt.GlobalColor.transparent)
    painter = QtGui.QPainter(pm)
    for i, c in enumerate(colors):
        painter.fillRect(i * SWATCH_PX + 1, 1, SWATCH_PX - 2, SWATCH_PX - 2, QtGui.QColor(c))
    painter.end()
    return QtGui.QIcon(pm)



def set_max_rr(spin: "QtWidgets.QDoubleSpinBox", value: float) -> None:
    """Show the Max RR *value* in its spin box: "none" (0) when there is no
    upper bound (not finite, or not positive)."""
    v = float(value)
    spin.setValue(v if np.isfinite(v) and v > 0 else spin.minimum())

class _AlignedForm(QtWidgets.QFormLayout):
    """A form whose labels share one width with the other sections'."""

    def addRow(self, *args) -> None:                       # noqa: N802 (Qt name)
        if len(args) == 2 and isinstance(args[0], str):
            lbl = QtWidgets.QLabel(args[0])
            lbl.setMinimumWidth(LABEL_WIDTH)
            super().addRow(lbl, args[1])
        elif len(args) == 1 and isinstance(args[0], QtWidgets.QWidget):
            spacer = QtWidgets.QLabel("")
            spacer.setMinimumWidth(LABEL_WIDTH)
            super().addRow(spacer, args[0])
        else:
            super().addRow(*args)


class SettingsDialog(QtWidgets.QDialog):
    def __init__(self, window: "MainWindow") -> None:
        super().__init__(window)
        self.setWindowTitle("Recording settings")
        host = window.figures
        outer = QtWidgets.QVBoxLayout(self)
        outer.setSpacing(6)

        def section(title: str, note: str = "") -> QtWidgets.QFormLayout:
            """A titled section with a rule under its title, as the Tk
            Parameters dialog: Signal, Filters, Detection, Artifacts…"""
            head = QtWidgets.QLabel(title)
            from ecg.qt.widgets.shell import style_heading
            style_heading(head)
            outer.addSpacing(4)
            outer.addWidget(head)
            rule = QtWidgets.QFrame(objectName="Rule")
            rule.setFrameShape(QtWidgets.QFrame.Shape.HLine)
            outer.addWidget(rule)
            if note:
                lbl = QtWidgets.QLabel(note)
                lbl.setProperty("muted", True)
                lbl.setWordWrap(True)
                outer.addWidget(lbl)
            f = _AlignedForm()
            f.setContentsMargins(8, 2, 0, 2)
            outer.addLayout(f)
            return f

        def note_below(text: str) -> None:
            lbl = QtWidgets.QLabel(text)
            lbl.setProperty("muted", True)
            lbl.setWordWrap(True)
            lbl.setContentsMargins(8, 0, 0, 0)
            outer.addWidget(lbl)

        def num(value: float, lo: float, hi: float, decimals: int = 1,
                step: float = 1.0) -> QtWidgets.QDoubleSpinBox:
            sp = QtWidgets.QDoubleSpinBox()
            sp.setRange(lo, hi)
            sp.setDecimals(decimals)
            sp.setSingleStep(step)
            sp.setValue(value)
            return sp

        form = section("Signal")
        self.ed_channel = QtWidgets.QLineEdit("")
        self.ed_channel.setPlaceholderText("chosen when a file opens")
        form.addRow("Channel", self.ed_channel)
        self.chk_ecg_like = QtWidgets.QCheckBox("Open the most ECG-like channel directly")
        self.chk_ecg_like.setToolTip(
            "On (default): the channel that looks like an ECG opens at once (the list "
            "is still shown when none does); Open ▾ > Change channel… or Choose… on the "
            "Recording sheet loads another. Off: opening a file asks which channel.")
        from ecg.io import channel_prefs
        self.chk_ecg_like.setChecked(channel_prefs.open_most_ecg_like())
        self.chk_ecg_like.toggled.connect(
            lambda on: channel_prefs.save({"open_most_ecg_like": bool(on)}))
        form.addRow("", self.chk_ecg_like)
        # 0 = read from the file. A file without its rate asks for it (no
        # default rate: a file read at another's rate was off by that factor).
        self.sp_fs = num(0, 0, 1_000_000, 0, 100)
        self.sp_fs.setSpecialValueText("from the file")
        self.sp_fs.setToolTip("Read from the file. A file that does not give its rate asks "
                              "for it when opened; the rate entered is stated in the exports.")
        form.addRow("Sampling rate (Hz, if not in the file)", self.sp_fs)
        self.sp_t0 = num(0.0, 0, 1e7, 1)
        self.sp_t1 = num(0.0, 0, 1e7, 1)
        form.addRow("Crop: start (s, 0 = beginning)", self.sp_t0)
        form.addRow("Crop: end (s, 0 = end)", self.sp_t1)

        form = section("Filters", "Used when Filtering is ticked on the Signal & Detection "
                                  "bar.")
        self.sp_lp = num(MouseECG.BP_LO_HZ, 0.01, 1000, 2, 0.5)
        self.sp_hp = num(MouseECG.BP_HI_HZ, 1, 10000, 1, 10)
        form.addRow("Band-pass low cut-off (Hz)", self.sp_lp)
        form.addRow("Band-pass high cut-off (Hz)", self.sp_hp)
        self.chk_notch = QtWidgets.QCheckBox("50 Hz notch")
        form.addRow("", self.chk_notch)
        self.cb_clean = QtWidgets.QComboBox()
        self.cb_clean.addItems(CLEAN_METHODS)
        form.addRow("Signal cleaning", self.cb_clean)
        note_below("none (default): band-pass and notch only. The other choices are NeuroKit2's, "
                   "made for human ECG: they smear the mouse QRS and can move the peaks.")
        self.chk_invert = QtWidgets.QCheckBox("Invert signal polarity before detection")
        form.addRow("", self.chk_invert)

        form = section("Detection")
        self.sp_minrr = num(MouseECG.MIN_RR_MS, 1, 5000, 1)
        # Max RR: 0 shows "none" -- no upper bound, the default (every long
        # interval kept in HR and HRV); a value excludes longer intervals.
        self.sp_maxrr = num(0.0, 0, 10000, 1)
        self.sp_maxrr.setSpecialValueText("none")
        self.sp_maxrr.setToolTip(
            "Max RR: none (default) = no upper bound, every long interval is kept "
            "in HR and HRV. Set a value to exclude longer RR intervals "
            "(e.g. 333 ms = 180 bpm for an awake mouse).")
        form.addRow("Min R-R distance (ms)", self.sp_minrr)
        form.addRow("Max R-R for HRV (ms)", self.sp_maxrr)
        self.sp_sg_fs = num(10_000, 100, 100_000, 0, 1000)
        self.sp_sg_win = num(20.0, 1, 200, 1)
        form.addRow("SG target fs (Hz)", self.sp_sg_fs)
        form.addRow("SG window (ms)", self.sp_sg_win)
        self.chk_stim = QtWidgets.QCheckBox("Remove stimulation artifacts")
        self.chk_stim.setToolTip("Drops the peaks on a pulse of the file's STIM channels that "
                                 "do not look like a beat. Applied by Detect peaks, with "
                                 "Filtering off only.")
        form.addRow("", self.chk_stim)
        note_below("SG + Derivative: resample → Savitzky-Golay derivative → R detection. "
                   "The method and the threshold are on the Signal & Detection bar.")

        form = section("Artifacts")
        self.chk_artifact = QtWidgets.QCheckBox("Auto-correct on Analyze (off by default)")
        form.addRow(self.chk_artifact)
        note_below("Off recommended: Review artifacts… (Signal quality panel) shows each "
                   "correction before it is applied. Auto-correct removes ectopic / "
                   "non-physiological beats without review.")

        # Analyze all computes every module (ecg.qt.analyze_all); the two long
        # or experimental steps can be left out (~/.ecg_analyze_all.json).
        from ecg.io import analyze_all_prefs
        form = section("Analyze all includes")
        prefs = analyze_all_prefs.load()
        self.chk_aa_intervals = QtWidgets.QCheckBox("Intervals (Morphology & Intervals)")
        self.chk_aa_breathing = QtWidgets.QCheckBox("Breathing")
        for key, chk in (("intervals", self.chk_aa_intervals),
                         ("breathing", self.chk_aa_breathing)):
            chk.setChecked(prefs.get(key, True))
            chk.toggled.connect(self._save_analyze_all)
            form.addRow(chk)
        self.chk_aa_save = QtWidgets.QCheckBox("Save the session when Analyze all ends")
        self.chk_aa_save.setChecked(prefs.get(analyze_all_prefs.SAVE_SESSION, False))
        self.chk_aa_save.setToolTip("Once every step has run (not when it is stopped), the "
                                    "session is saved as with Save Session.")
        self.chk_aa_save.toggled.connect(self._save_analyze_all)
        form.addRow(self.chk_aa_save)
        note_below("Analyze all runs the core analysis, then epochs, autonomic, intervals, "
                   "events and breathing in the background; the button reads Stop meanwhile.")

        # The colours of the charts, on screen and in the exported figures
        # (ecg.core.chart_themes); the interface keeps its own.
        form = section("Chart colours")
        self.cb_chart_theme = QtWidgets.QComboBox()
        self.cb_chart_theme.setIconSize(QtCore.QSize(8 * SWATCH_PX, SWATCH_PX))
        for name in chart_themes.names():
            self.cb_chart_theme.addItem(swatch_icon(name), name)
            i = self.cb_chart_theme.count() - 1
            self.cb_chart_theme.setItemData(i, chart_themes.get(name).description,
                                            QtCore.Qt.ItemDataRole.ToolTipRole)
        self.cb_chart_theme.setCurrentText(theme.chart_theme())
        form.addRow("Palette", self.cb_chart_theme)
        self.lbl_chart_theme = QtWidgets.QLabel()
        self.lbl_chart_theme.setProperty("muted", True)
        self.lbl_chart_theme.setWordWrap(True)
        self.lbl_chart_theme.setContentsMargins(8, 0, 0, 0)
        outer.addWidget(self.lbl_chart_theme)
        self._show_chart_theme_note()
        self.cb_chart_theme.currentTextChanged.connect(self._chart_theme_chosen)

        outer.addSpacing(8)
        close = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Close)
        close.rejected.connect(self.hide)
        reset = close.addButton("Reset to mouse ECG defaults",
                                QtWidgets.QDialogButtonBox.ButtonRole.ResetRole)
        reset.clicked.connect(self.reset_defaults)
        outer.addWidget(close)

        self.win = window
        det = window.detection
        # The Tk widget names FilterParams.from_widgets, the controllers and
        # the session restore read and write.
        host.sw_filtering = Field(det.chk_filter)
        host.cb_det_method = Field(det.cb_method, data=True)
        host.sl_thr = Field(det.sp_thr)
        host.ent_thr = Field(det.sp_thr)
        host.ent_channel = Field(self.ed_channel)
        host.ent_fs = Field(self.sp_fs)
        host.ent_t_start = Field(self.sp_t0)
        host.ent_t_end = Field(self.sp_t1)
        host.ent_lp = Field(self.sp_lp)
        host.ent_hp = Field(self.sp_hp)
        host.sw_notch = Field(self.chk_notch)
        host.cb_clean = Field(self.cb_clean)
        host.ent_minrr = Field(self.sp_minrr)
        host.ent_maxrr = Field(self.sp_maxrr)
        host.sw_invert_signal = Field(self.chk_invert)
        host.sw_stim_artifacts = Field(self.chk_stim)
        host.sw_artifact = Field(self.chk_artifact)
        host.ent_sg_target_fs = Field(self.sp_sg_fs)
        host.ent_sg_window_ms = Field(self.sp_sg_win, text=True)

    def _show_chart_theme_note(self) -> None:
        self.lbl_chart_theme.setText(
            chart_themes.get(self.cb_chart_theme.currentText()).description
            + ". The charts and the exported figures follow it; each colour is "
              "adjusted to stay readable in light and dark mode.")

    def _chart_theme_chosen(self, name: str) -> None:
        self._show_chart_theme_note()
        self.win.set_chart_theme(name)

    def _save_analyze_all(self, *_a: object) -> None:
        from ecg.io import analyze_all_prefs
        analyze_all_prefs.save({"intervals": self.chk_aa_intervals.isChecked(),
                                "breathing": self.chk_aa_breathing.isChecked(),
                                analyze_all_prefs.SAVE_SESSION: self.chk_aa_save.isChecked()})

    def reset_defaults(self) -> None:
        """ECGApp._reset_params: channel, sampling rate, crop, band-pass, RR
        bounds and the SG + Derivative options back to FilterParams'
        defaults (the switches stay as they are, as in Tk)."""
        from ecg.core.models import FilterParams
        fp = FilterParams()
        self.ed_channel.setText(fp.channel)
        self.sp_fs.setValue(0)       # from the file
        self.sp_t0.setValue(float(fp.t_start))
        self.sp_t1.setValue(float(fp.t_end))
        self.sp_lp.setValue(float(fp.lp))
        self.sp_hp.setValue(float(int(fp.hp)))
        self.sp_minrr.setValue(float(fp.min_rr_ms))
        set_max_rr(self.sp_maxrr, fp.max_rr_ms)
        self.sp_sg_fs.setValue(float(fp.sg_target_fs))
        self.sp_sg_win.setValue(20.0)
