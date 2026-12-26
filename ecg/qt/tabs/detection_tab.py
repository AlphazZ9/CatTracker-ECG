# -*- coding: utf-8 -*-
"""
ecg.qt.tabs.detection_tab
-------------------------
Signal & Detection: choose the detector and the filtering, Detect peaks,
adjust the threshold, see the trace and its peaks.

The computations are the app's own: ecg.services.detection_service.
load_and_detect (in a background job) and ecg.core.peak_editing.
apply_peak_edits (threshold changes, on the main thread, debounced as in
the Tk interface). The tab writes the results into the window's Recording
(ecg.core.recording); the plot only displays them.
"""
from __future__ import annotations

import logging
from pathlib import Path

from typing import TYPE_CHECKING, Any, Callable, Optional

import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets

from ecg.core.gaps import gap_noise_regions, gaps_status, merge_gap_regions
from ecg.core.models import FilterParams, MouseECG
from ecg.core.quality import ARTIFACT, plural, signal_quality
from ecg.core.peak_editing import (apply_click_edit, apply_peak_edits, edit_at_click,
                                   push_undo, undo_redo)
from ecg.qt import theme
from ecg.qt.widgets.ecg_plot import EcgPlot
from ecg.services.detection_service import load_and_detect

if TYPE_CHECKING:
    from ecg.qt.main_window import MainWindow

log = logging.getLogger("ecg")

# Method box: label -> FilterParams.detection_method. The Tk interface
# starts on SG + Derivative; so does this one.
METHODS = (("Auto (NeuroKit2)", "auto"), ("SG + Derivative", "sg_derivative"),
           ("Wavelet (CWT)", "wavelet"), ("Envelope Max", "envelope_max"),
           ("ML Detector", "ml"))
DEFAULT_METHOD = "sg_derivative"
THRESH_MIN, THRESH_MAX, THRESH_DEFAULT = 0.01, 2.0, 0.50   # Tk slider range and start
THRESH_DEBOUNCE_MS = 150
# The quality panel's list of what to look at on the trace.
PLACES_TITLE = "Places to check"
BREAK_REDETECT_TOL_MS = 5.0     # AnalysisController.BREAK_REDETECT_TOL_MS
WINDOW_PRESETS_S = (1.0, 2.0, 5.0, 10.0)   # the view's lengths offered as one click
NARROW_PX = 1300                            # below this page width, a more compact bar


class DetectionTab(QtWidgets.QWidget):
    def __init__(self, window: "MainWindow") -> None:
        super().__init__(window)
        self.win = window
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(24, 16, 24, 10)
        lay.setSpacing(12)
        self._build_view_controls()
        self._build_detection_bar(lay)
        tools, more, left, body = self._build_ecg_card(lay)
        self._build_more_menu(tools, more)
        self._build_heart_rate_card(left, body)
        self._build_status_row(lay)
        self._connect_state()

    def _build_view_controls(self) -> None:
        """The view's controls (placed in the ECG card's navigation row): its
        length, the trace shown (filtered / raw); the summary line and the
        Detection… menu, kept hidden for the context strip and the search."""
        from ecg.qt.widgets.shell import Segmented
        self.lbl_summary = QtWidgets.QLabel("Open a recording, then detect its peaks.")
        self.lbl_summary.setProperty("muted", True)
        self.lbl_summary.hide()                  # the context strip says it (as Tk)
        self.seg_window = Segmented([f"{w:g} s" for w in WINDOW_PRESETS_S], exclusive=False)
        self.seg_window.setToolTip("Length of the view")
        for b, w in zip(self.seg_window.buttons, WINDOW_PRESETS_S):
            b.clicked.connect(lambda _c=False, w=w: self.set_view_width(w))
        self.seg_trace = Segmented(["Filtered", "Raw"])
        self.seg_trace.setToolTip("The trace shown: the filtered signal the peaks were found "
                                  "on, or the raw one (display only)")
        self.seg_trace.buttons[0].setChecked(True)
        for b in self.seg_trace.buttons:
            b.clicked.connect(lambda _c=False: self._show_trace())
        # The detection bar is on the page (as Tk); this button is kept for
        # the search's "Detection settings" only.
        self.btn_detection = QtWidgets.QToolButton()
        self.btn_detection.setText("Detection…")
        self.btn_detection.setToolTip("Method, filtering and threshold of the R-peak detection")
        self.btn_detection.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        det_menu = QtWidgets.QMenu(self.btn_detection)
        self.btn_detection.setMenu(det_menu)
        self.btn_detection.hide()

    def _build_detection_bar(self, lay: QtWidgets.QVBoxLayout) -> None:
        """The detection bar: method, filtering, threshold, RR bounds (and,
        added later, polarity, annotations, noisy regions)."""
        # ── detection bar (as Tk): method, threshold, RR bounds, filtering,
        #    annotations, noisy regions ──
        bar = QtWidgets.QFrame(objectName="Card")
        row = QtWidgets.QHBoxLayout(bar)
        row.setContentsMargins(14, 10, 14, 10)
        row.setSpacing(8)
        self.lbl_method = QtWidgets.QLabel("Method")
        row.addWidget(self.lbl_method)
        self.cb_method = QtWidgets.QComboBox()
        # As wide as its longest method (a longer label was cut).
        self.cb_method.setSizeAdjustPolicy(
            QtWidgets.QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.cb_method.setSizePolicy(QtWidgets.QSizePolicy.Policy.Fixed,
                                     QtWidgets.QSizePolicy.Policy.Fixed)
        for label, key in METHODS:
            self.cb_method.addItem(label, key)
        self.cb_method.setCurrentIndex([k for _l, k in METHODS].index(DEFAULT_METHOD))
        row.addWidget(self.cb_method)
        self.chk_filter = QtWidgets.QCheckBox("Filtering")
        self.chk_filter.setToolTip("Band-pass, optional notch and NeuroKit2 ecg_clean before "
                                   "detection (off: detection on the raw signal)")
        row.addWidget(self.chk_filter)
        row.addSpacing(10)
        lbl = QtWidgets.QLabel("Threshold")
        lbl.setToolTip("Fraction of the median R-peak height a candidate must reach")
        row.addWidget(lbl)
        self.sl_thr = QtWidgets.QSlider(QtCore.Qt.Orientation.Horizontal)
        self.sl_thr.setRange(int(THRESH_MIN * 100), int(THRESH_MAX * 100))
        self.sl_thr.setValue(int(THRESH_DEFAULT * 100))
        self.sl_thr.setMinimumWidth(140)
        row.addWidget(self.sl_thr, 1)
        self.sp_thr = QtWidgets.QDoubleSpinBox()
        self.sp_thr.setRange(THRESH_MIN, THRESH_MAX)
        self.sp_thr.setSingleStep(0.01)
        self.sp_thr.setDecimals(2)
        self.sp_thr.setValue(THRESH_DEFAULT)
        row.addWidget(self.sp_thr)
        self.lbl_thr = QtWidgets.QLabel("× median R")
        self.lbl_thr.setProperty("muted", True)
        row.addWidget(self.lbl_thr)
        row.addSpacing(10)
        self.btn_detect = QtWidgets.QPushButton("Detect peaks")
        self.btn_detect.setProperty("action", True)
        self.btn_detect.setToolTip("Find the R peaks with the method and filtering above (Ctrl+D)")
        self.btn_detect.setEnabled(False)
        self.btn_detect.clicked.connect(self.detect)
        self.btn_detect.hide()               # the header's Detect peaks (as Tk)
        row.addSpacing(6)
        self.sp_minrr_bar, self.sp_maxrr_bar = QtWidgets.QDoubleSpinBox(), QtWidgets.QDoubleSpinBox()
        for sp, label, tip in ((self.sp_minrr_bar, "Min RR (ms)", "Shortest RR interval kept"),
                               (self.sp_maxrr_bar, "Max RR (ms)",
                                "Longest RR interval used for HRV")):
            lbl = QtWidgets.QLabel(label)
            lbl.setProperty("muted", True)
            row.addWidget(lbl)
            sp.setRange(1.0, 10000.0)
            sp.setDecimals(1)
            sp.setToolTip(tip + " (also in Settings…)")
            if sp is self.sp_maxrr_bar:       # as in Settings: 0 = "none", no bound
                sp.setMinimum(0.0)
                sp.setSpecialValueText("none")
            sp.setMaximumWidth(92)
            row.addWidget(sp)
        self.btn_agreement = QtWidgets.QPushButton("Check agreement")
        self.btn_agreement.setEnabled(False)
        self.btn_agreement.setToolTip("Run the other detectors on the same filtered signal and "
                                      "circle the accepted beats none of them found")
        self.btn_agreement.clicked.connect(self.check_agreement)
        lay.addWidget(bar)
        self._bar_row = row
        # Read in the summary line and the status row rather than on the bar.
        self.lbl_peaks = QtWidgets.QLabel("Peaks: —")
        self.lbl_quality = QtWidgets.QLabel("Quality: —")
        from ecg.qt.widgets.shell import autohide
        # Shown only with something to say: empty, its line left a gap under
        # the cards at the foot of the page.
        self.lbl_agreement = autohide(QtWidgets.QLabel(""))

    def _build_ecg_card(self, lay: QtWidgets.QVBoxLayout) -> tuple:
        """The ECG card: navigation row, tools row and the trace. Returns
        (tools row, More menu, left column, body row) for the next steps."""
        from ecg.qt.widgets.shell import Segmented
        # ── the ECG, with its tools ──
        ecg_card = QtWidgets.QFrame(objectName="Card")
        ecg_lay = QtWidgets.QVBoxLayout(ecg_card)
        ecg_lay.setContentsMargins(14, 10, 14, 6)
        ecg_lay.setSpacing(6)
        nav = QtWidgets.QHBoxLayout()            # navigation: what is shown
        nav.setSpacing(8)
        tools = QtWidgets.QHBoxLayout()          # tools: what a click does
        tools.setSpacing(8)
        head = QtWidgets.QLabel("ECG signal")
        from ecg.qt.widgets.shell import style_heading
        style_heading(head)
        nav.addWidget(head)
        self.lbl_view = QtWidgets.QLabel("")
        self.lbl_view.setProperty("muted", True)
        nav.addWidget(self.lbl_view)
        # Tk's ⏮ ◀ ▶ ⏭: the start, one view back / on, the end (the keyboard's
        # ← → move by part of a view).
        for text, tip, fn in (
                ("⏮", "The start of the recording", lambda: self.go_to(0.0)),
                ("◀", "One view back (PgUp)", lambda: self.page(-1)),
                ("▶", "One view on (PgDn)", lambda: self.page(+1)),
                ("⏭", "The end of the recording", lambda: self.go_to(self._end()))):
            b = QtWidgets.QPushButton(text)
            b.setToolTip(tip)
            b.setFixedWidth(30)
            b.setStyleSheet("padding: 2px 0;")
            b.clicked.connect(fn)
            nav.addWidget(b)
        nav.addSpacing(10)
        self.legend = QtWidgets.QHBoxLayout()
        self.legend.setSpacing(12)
        self._legend_icons = []
        for kind, text in (("peak", "R peak"), ("rejected", "Rejected"), ("excluded", "Excluded"),
                           ("added", "Added"), ("check", "Unconfirmed"), ("noise", "Noisy")):
            item = QtWidgets.QHBoxLayout()
            item.setSpacing(5)
            icon = QtWidgets.QLabel()
            self._legend_icons.append((kind, icon))
            item.addWidget(icon)
            lbl = QtWidgets.QLabel(text)
            lbl.setProperty("muted", True)
            item.addWidget(lbl)
            self.legend.addLayout(item)
        nav.addStretch(1)
        nav.addWidget(self.seg_trace)
        nav.addWidget(self.seg_window)
        self._nav_row = nav
        # Edit peaks / Mark noise (Tk's two toggles): one at a time, and none
        # while a zoom tool of the trace (Pan, Zoom) is on. Without any, a
        # drag moves the time window and the wheel zooms it.
        self.seg_tools = Segmented([], exclusive=False)
        self.btn_edit = QtWidgets.QPushButton("Edit peaks")
        self.btn_edit.setCheckable(True)
        self.btn_edit.setEnabled(False)
        self.btn_edit.setToolTip("Left click near a peak: exclude / include it. Right click: add a "
                                 "peak at the local maximum (replacing a peak too close), or remove "
                                 "a peak added by hand.")
        self.btn_mark_noise = QtWidgets.QPushButton("Mark noise")
        self.btn_mark_noise.setCheckable(True)
        self.btn_mark_noise.setEnabled(False)
        self.btn_mark_noise.setToolTip("Drag over a noisy stretch to leave its RR intervals out "
                                       "of HR / HRV; right click a noisy region to remove it")
        for b in (self.btn_edit, self.btn_mark_noise):
            self.seg_tools.add_button(b, tool=True)
        self.btn_edit.toggled.connect(self._edit_toggled)
        self.btn_mark_noise.toggled.connect(self._mark_noise_toggled)
        tools.addWidget(self.seg_tools)
        self.chk_free = QtWidgets.QCheckBox("Free placement")
        self.chk_free.setToolTip("Right click adds the peak exactly where clicked (no snapping, "
                                 "no replacement)")
        self.chk_free.setVisible(False)
        tools.addWidget(self.chk_free)
        self.btn_undo = QtWidgets.QPushButton("Undo")
        self.btn_redo = QtWidgets.QPushButton("Redo")
        self.btn_undo.setToolTip("Undo the last peak edit (Ctrl+Z)")
        self.btn_redo.setToolTip("Redo (Ctrl+Y)")
        self.btn_undo.clicked.connect(self.undo)
        self.btn_redo.clicked.connect(self.redo)
        tools.addWidget(self.btn_undo)
        tools.addWidget(self.btn_redo)
        # Undo / Redo are the header's (on every page, Ctrl+Z / Ctrl+Y): these
        # two only keep the state (enabled or not) the header follows.
        self.btn_undo.hide()
        self.btn_redo.hide()
        self.btn_strip = QtWidgets.QPushButton("RR · HR")
        self.btn_strip.setCheckable(True)
        self.btn_strip.setToolTip("The RR and the heart rate of each beat under the trace")
        tools.addWidget(self.btn_strip)
        # Less frequent: in a menu.
        self.btn_more = QtWidgets.QToolButton()
        self.btn_more.setText("More")
        self.btn_more.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        self.btn_more.setToolTip("Clear edits, artifacts, annotations, noisy regions, go to a time")
        more = QtWidgets.QMenu(self.btn_more)
        self.btn_more.setMenu(more)
        tools.addWidget(self.btn_more)
        tools.addStretch(1)
        ecg_lay.addLayout(nav)
        ecg_lay.addLayout(tools)
        self.lbl_edit = QtWidgets.QLabel("")
        self.lbl_edit.setProperty("muted", True)
        self.lbl_edit.setVisible(False)
        ecg_lay.addWidget(self.lbl_edit)
        self.plot = EcgPlot()
        self.plot.time_clicked.connect(self._clicked)
        self.plot.span_drawn.connect(self._noise_drawn)
        self.plot.hovered.connect(self._hovered)
        # The legend of the marks on the bar under the trace (Tk's was in the
        # plot): the tools row above keeps its width for the buttons.
        legend_box = QtWidgets.QWidget()
        legend_box.setLayout(self.legend)
        self.legend.setContentsMargins(12, 0, 12, 0)
        self.plot.add_to_navbar(legend_box)
        self.plot.nav_mode_changed.connect(self._nav_mode_changed)
        # The readouts of the view (span, presets, heart rate in view) follow
        # it at most every 80 ms: a label's new text re-lays the window out,
        # and that on every step of a drag made moving the view jerky.
        self._view_timer = QtCore.QTimer(self, singleShot=True, interval=80)
        self._view_timer.timeout.connect(self._view_readouts)
        self.plot.window_changed.connect(self._view_moved)
        ecg_lay.addWidget(self.plot, 1)
        body = QtWidgets.QHBoxLayout()
        body.setSpacing(12)
        left = QtWidgets.QVBoxLayout()
        left.setSpacing(12)
        left.addWidget(ecg_card, 1)
        body.addLayout(left, 1)
        lay.addLayout(body, 1)
        return tools, more, left, body

    def _build_more_menu(self, tools: QtWidgets.QHBoxLayout, more: QtWidgets.QMenu) -> None:
        """Clear edits, Review artifacts, Annotations, Noisy regions (buttons
        on the bar and the tools row, and entries of the More menu), the
        polarity hint, and the menu's Go to."""
        # The menu's entries: kept as buttons too (the same commands).
        self.btn_clear_edits = QtWidgets.QPushButton("Clear edits")
        self.btn_clear_edits.setToolTip("Re-include every peak excluded by hand and remove every "
                                        "peak added by hand (Undo brings them back)")
        self.btn_clear_edits.clicked.connect(self.clear_edits)
        self.btn_review = QtWidgets.QPushButton("Review artifacts…")
        self.btn_review.setEnabled(False)
        self.btn_review.setToolTip("Find the RR artifacts (non-physiological, ectopic, "
                                   "duplicate) and decide for each: keep or remove")
        self.btn_review.clicked.connect(self._review)
        self.btn_annotations = QtWidgets.QPushButton("Annotations")
        self.btn_annotations.setToolTip("Labelled periods of the recording (drug, stimulus, "
                                        "sleep...): drawn on the traces and the time course")
        self.btn_annotations.clicked.connect(lambda: self.open_periods("annotation"))
        self.btn_noise = QtWidgets.QPushButton("Noisy regions")
        self.btn_noise.setToolTip("Stretches too noisy to trust: their RR intervals are left "
                                  "out of HR / HRV at the next Analyze")
        self.btn_noise.clicked.connect(lambda: self.open_periods("noise"))
        # On the detection bar (Annotations, Noisy regions), beside the tools
        # (Clear edits) and in the quality panel (Review artifacts), as Tk;
        # the More menu lists them too.
        # Shown only when the R waves of the trace look negative.
        self.btn_polarity = QtWidgets.QPushButton("Polarity: invert?")
        self.btn_polarity.setToolTip("The R waves of this trace look negative (most windows "
                                     "of the recording vote so): the detectors expect them "
                                     "upward. Click to invert the signal and detect again.")
        self.btn_polarity.clicked.connect(self.invert_from_hint)
        self.btn_polarity.hide()
        self._bar_row.addWidget(self.btn_polarity)
        self._bar_row.addWidget(self.btn_annotations)
        self._bar_row.addWidget(self.btn_noise)
        tools.insertWidget(tools.indexOf(self.btn_undo), self.btn_clear_edits)
        self._more_actions = {}
        for key, btn in (("clear", self.btn_clear_edits), ("review", self.btn_review),
                         ("annotations", self.btn_annotations), ("noise", self.btn_noise)):
            act = more.addAction(btn.text())
            act.setToolTip(btn.toolTip())
            act.triggered.connect(btn.click)
            self._more_actions[key] = act
        more.addSeparator()
        goto = QtWidgets.QWidget()
        gl = QtWidgets.QHBoxLayout(goto)
        gl.setContentsMargins(12, 4, 12, 4)
        gl.addWidget(QtWidgets.QLabel("Go to (s)"))
        self.sp_goto = QtWidgets.QDoubleSpinBox()
        self.sp_goto.setRange(0.0, 1e7)
        self.sp_goto.setDecimals(3)
        self.sp_goto.setToolTip("Start of the view, in seconds (Enter or Go)")
        self.sp_goto.editingFinished.connect(lambda: self.go_to(self.sp_goto.value()))
        gl.addWidget(self.sp_goto)
        b_go = QtWidgets.QPushButton("Go")
        b_go.clicked.connect(lambda: self.go_to(self.sp_goto.value()))
        gl.addWidget(b_go)
        wa = QtWidgets.QWidgetAction(more)
        wa.setDefaultWidget(goto)
        more.addAction(wa)
        more.aboutToShow.connect(self._sync_more_menu)

    def _build_heart_rate_card(self, left: QtWidgets.QVBoxLayout,
                               body: QtWidgets.QHBoxLayout) -> None:
        """The heart-rate card under the trace (the number, the analysis
        window and the whole-recording navigator), and the quality panel."""
        # ── heart rate: the number, and the whole recording as navigator ──
        hr_card = QtWidgets.QFrame(objectName="Card")
        hr_lay = QtWidgets.QHBoxLayout(hr_card)
        # Compact: the trace above is what the page is for; the navigator
        # takes the width, the number a narrow column.
        hr_lay.setContentsMargins(14, 6, 12, 6)
        hr_lay.setSpacing(12)
        figs = QtWidgets.QVBoxLayout()
        figs.setSpacing(2)
        head = QtWidgets.QLabel("Heart rate")
        from ecg.qt.widgets.shell import style_heading
        style_heading(head)
        figs.addWidget(head)
        big = QtWidgets.QHBoxLayout()
        big.setSpacing(6)
        self.lbl_hr = QtWidgets.QLabel("—")
        self.lbl_hr.setProperty("role", "big")
        self.lbl_hr.setStyleSheet("font-size: 23pt;")
        big.addWidget(self.lbl_hr, 0, QtCore.Qt.AlignmentFlag.AlignBottom)
        unit = QtWidgets.QLabel("bpm")
        unit.setProperty("role", "unit")
        big.addWidget(unit, 0, QtCore.Qt.AlignmentFlag.AlignBottom)
        big.addStretch(1)
        figs.addLayout(big)
        self.lbl_hr_range = QtWidgets.QLabel("median in view")
        self.lbl_hr_range.setProperty("muted", True)
        figs.addWidget(self.lbl_hr_range)
        self.lbl_hr_whole = QtWidgets.QLabel("")
        self.lbl_hr_whole.setProperty("muted", True)
        figs.addWidget(self.lbl_hr_whole)
        figs.addStretch(1)
        side = QtWidgets.QWidget()
        side.setFixedWidth(150)
        side.setLayout(figs)
        hr_lay.addWidget(side)
        # The analysis window above the whole-recording navigator: the part
        # of the recording Analyze uses (was in the context strip).
        nav_col = QtWidgets.QVBoxLayout()
        nav_col.setSpacing(4)
        wrow = QtWidgets.QHBoxLayout()
        wrow.setSpacing(6)
        wl = QtWidgets.QLabel("Analysis window")
        wl.setProperty("muted", True)
        wrow.addWidget(wl)
        self._window_row = wrow
        wrow.addStretch(1)
        nav_col.addLayout(wrow)
        nav_col.addWidget(self.plot.over_view, 1)
        hr_lay.addLayout(nav_col, 1)
        left.addWidget(hr_card)
        body.addWidget(self._build_quality_panel())

    def _build_status_row(self, lay: QtWidgets.QVBoxLayout) -> None:
        """The status row (agreement), the flagged-beat steps of the
        navigation row and the analysis window's fields."""
        # ── status: flagged beats, the analysis window ──
        status = QtWidgets.QHBoxLayout()
        status.setSpacing(8)
        status.addSpacing(14)
        self.lbl_agreement.setProperty("muted", True)
        status.addWidget(self.lbl_agreement)
        status.addSpacing(14)
        self.lbl_to_check = QtWidgets.QLabel("Flagged beats")
        self.lbl_to_check.setProperty("muted", True)
        self._nav_row.insertWidget(self._nav_row.count() - 2, self.lbl_to_check)
        for text, step, tip in (("‹", -1, "The previous beat flagged on the tachogram, centred"),
                                ("›", +1, "The next beat flagged on the tachogram, centred")):
            b = QtWidgets.QPushButton(text)
            b.setToolTip(tip)
            b.setFixedWidth(34)
            b.clicked.connect(lambda _c=False, d=step: self.step_spike(d))
            self._nav_row.insertWidget(self._nav_row.count() - 2, b)
        status.addSpacing(14)
        self.btn_review_link = QtWidgets.QPushButton("Review artifacts")
        self.btn_review_link.setProperty("link", True)
        self.btn_review_link.setToolTip(self.btn_review.toolTip())
        self.btn_review_link.clicked.connect(self.btn_review.click)
        self.btn_review_link.setEnabled(False)
        self.btn_review_link.hide()
        status.addStretch(1)
        self.lbl_window = QtWidgets.QLabel("")       # read in the context strip's place
        self.lbl_window.hide()
        self.btn_window = QtWidgets.QToolButton()
        self.btn_window.setText("Change")
        self.btn_window.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        self.btn_window.setToolTip("The part of the recording Analyze uses")
        wmenu = QtWidgets.QMenu(self.btn_window)
        self.btn_window.setMenu(wmenu)
        wbox = QtWidgets.QWidget()
        wl = QtWidgets.QHBoxLayout(wbox)
        wl.setContentsMargins(12, 6, 12, 6)
        wl.addWidget(QtWidgets.QLabel("From (s)"))
        self.ed_win0, self.ed_win1 = QtWidgets.QLineEdit(), QtWidgets.QLineEdit()
        for ed, ph in ((self.ed_win0, "start"), (self.ed_win1, "end")):
            ed.setPlaceholderText(ph)
            ed.setMaximumWidth(80)
            ed.setToolTip("The part of the recording Analyze uses (empty = signal start / "
                          "end); applied at the next Analyze")
            ed.returnPressed.connect(self.apply_analysis_window)
            wl.addWidget(ed)
            if ed is self.ed_win0:
                wl.addWidget(QtWidgets.QLabel("to"))
        b = QtWidgets.QPushButton("Apply")
        b.setProperty("action", True)
        b.clicked.connect(lambda: (self.apply_analysis_window(), wmenu.close()))
        wl.addWidget(b)
        b = QtWidgets.QPushButton("Whole signal")
        b.setToolTip("The whole signal")
        b.clicked.connect(lambda: (self.reset_analysis_window(), wmenu.close()))
        wl.addWidget(b)
        wa = QtWidgets.QWidgetAction(wmenu)
        wa.setDefaultWidget(wbox)
        wmenu.addAction(wa)
        self.btn_window.hide()
        row = self._window_row
        for w in (self.ed_win0, self.ed_win1):
            w.setMaximumWidth(70)
        row.insertWidget(1, self.ed_win0)
        row.insertWidget(2, QtWidgets.QLabel("–"))
        row.insertWidget(3, self.ed_win1)
        row.insertWidget(4, QtWidgets.QLabel("s"))
        b_apply = QtWidgets.QPushButton("Apply")
        b_apply.setToolTip("Analyze on this part of the recording only")
        b_apply.clicked.connect(self.apply_analysis_window)
        b_full = QtWidgets.QPushButton("Full")
        b_full.setToolTip("The whole signal")
        b_full.clicked.connect(self.reset_analysis_window)
        for i, b in enumerate((b_apply, b_full)):
            row.insertWidget(5 + i, b)                # the height of every button
        self.lbl_window.show()
        self.lbl_window.setProperty("muted", True)
        row.addWidget(self.lbl_window)
        lay.addLayout(status)

    def _connect_state(self) -> None:
        """The initial state (undo buttons, RR · HR strip off, legend) and
        the debounce timers of the beat quality and the threshold."""
        self._update_undo_buttons()
        # The heart rate has its own card now: the strip is there on demand.
        self.win.figures.ui.rrhr_strip_visible = False
        on = False
        self.btn_strip.setChecked(on)
        self.plot.set_strip_visible(on)
        self.btn_strip.toggled.connect(self._strip_toggled)
        from ecg.qt import theme as _theme
        self._paint_legend(_theme.current())

        self._thr_timer = QtCore.QTimer(self, singleShot=True, interval=THRESH_DEBOUNCE_MS)
        self._thr_timer.timeout.connect(self.apply_threshold)
        self.sl_thr.valueChanged.connect(lambda v: self._set_threshold(v / 100.0, from_slider=True))
        self.sp_thr.valueChanged.connect(lambda v: self._set_threshold(v, from_slider=False))

    def resizeEvent(self, ev) -> None:
        """A narrow window: the bar drops its two quiet labels, shortens the
        slider and leaves Annotations / Noisy regions to the More menu (which
        lists them too) rather than cutting its buttons."""
        super().resizeEvent(ev)
        narrow = ev.size().width() < NARROW_PX
        self.lbl_thr.setVisible(not narrow)
        self.lbl_method.setVisible(not narrow)
        self.sl_thr.setMinimumWidth(80 if narrow else 140)
        for b in (getattr(self, "btn_annotations", None), getattr(self, "btn_noise", None)):
            if b is not None:
                b.setVisible(not narrow)
        # The ECG's navigation row: the span shown and "Flagged beats" give
        # way (in the overview and the ‹ › tooltips) so its buttons stay whole.
        for lbl in (getattr(self, "lbl_view", None), getattr(self, "lbl_to_check", None)):
            if lbl is not None:
                lbl.setVisible(not narrow)

    # ── parameters ──────────────────────────────────────────
    def threshold(self) -> float:
        return float(self.sp_thr.value())

    def params(self) -> dict:
        """The Detect peaks snapshot -- SessionController.snapshot_params:
        FilterParams.from_widgets on the Tk widget names the window's
        FigureHost publishes (this tab and the Settings dialog)."""
        host = self.win.figures
        params = FilterParams.from_widgets(host).to_dict()
        params["analysis_t_start"] = self.win.recording.analysis.t_start
        params["analysis_t_end"] = self.win.recording.analysis.t_end
        params["sg_window_ms"] = host._safe_float(getattr(host, "ent_sg_window_ms", None), 20.0)
        params["fs_entered"] = self.entered_fs()
        # The field's 0 is "from the file": the rate in the parameters is then
        # the default, as Tk's empty field gave (fs_entered says it is not one).
        params["fs"] = params["fs_entered"] or MouseECG.FS_DEFAULT
        return params

    # ── the rate of a file that does not give it ────────────
    def entered_fs(self) -> "Optional[int]":
        """The rate entered for the open file (Settings), None when there is
        none: then the file's own rate, or the question (ask_fs)."""
        ent = getattr(self.win.figures, "ent_fs", None)
        try:
            v = int(round(float(ent.get()))) if ent is not None else 0
        except (TypeError, ValueError):
            v = 0
        return v if v > 0 else None

    def ask_fs(self, bundle: dict, retry: "Callable[[], None]") -> None:
        """The file gives no sampling rate and none was entered: nothing is
        loaded until the user gives it; *retry* then runs. A rate assumed
        (the previous file's, a default) put every interval, heart rate and
        HRV value off by the same factor."""
        path = self.win.recording.signal.filepath
        name = Path(path or "").name
        n = int(bundle.get("needs_fs") or 0)
        rate, ok = QtWidgets.QInputDialog.getInt(
            self, "Sampling rate",
            f"{name} (channel {bundle.get('detected_ch') or '?'}) does not give its sampling "
            f"rate.\n{n:,} samples: at 1000 Hz {n / 1000:,.1f} s, at 2000 Hz "
            f"{n / 2000:,.1f} s.\n\nSampling rate (Hz):", 1000, 1, 1_000_000, 100)
        if self.win.recording.signal.filepath != path:
            return
        if not ok:
            self.win.set_status(f"No sampling rate for {name}: nothing computed — click "
                                "Detect peaks to enter it", warn=True)
            return
        ent = getattr(self.win.figures, "ent_fs", None)
        if ent is not None:
            ent.set(rate)
        retry()

    def _set_threshold(self, value: float, from_slider: bool) -> None:
        if from_slider:
            self.sp_thr.blockSignals(True)
            self.sp_thr.setValue(value)
            self.sp_thr.blockSignals(False)
        else:
            self.sl_thr.blockSignals(True)
            self.sl_thr.setValue(int(round(value * 100)))
            self.sl_thr.blockSignals(False)
        self._thr_timer.start()

    # ── Detect peaks ────────────────────────────────────────
    def file_opened(self) -> None:
        # The sampling rate is a property of the file, not a setting: one
        # entered for another file is cleared (another channel of the same
        # file keeps it).
        path = self.win.recording.signal.filepath
        if path != getattr(self, "_fs_for", None):
            self._fs_for = path
            ent = getattr(self.win.figures, "ent_fs", None)
            if ent is not None:
                ent.set(0)
        self.btn_detect.setEnabled(True)
        self.btn_edit.setChecked(False)
        self.btn_edit.setEnabled(False)
        self.btn_mark_noise.setChecked(False)
        self.btn_mark_noise.setEnabled(False)
        self.chk_free.setChecked(False)       # a new file: snapping again
        self.btn_review.setEnabled(False)
        self.btn_polarity.hide()
        self.btn_agreement.setEnabled(False)
        self.lbl_agreement.setText("")
        self.ed_win0.clear()
        self.ed_win1.clear()
        self._say_window("")
        self._update_undo_buttons()
        self.plot.clear()
        self.lbl_peaks.setText("Peaks: —")
        self.lbl_quality.setText("Quality —")
        for v in self.win.figures._quality_vals.values():
            v.setText("—")
        for sub in self._quality_subs.values():
            sub.setText("")
        self._fill_places(None)
        self.btn_review_link.setEnabled(False)
        self.seg_trace.buttons[0].setChecked(True)
        self.seg_trace.buttons[1].setChecked(False)
        self.lbl_summary.setText("Detect the peaks: choose the method and threshold, then "
                                 "Detect peaks.")
        self.lbl_view.setText("")
        self._show_hr()
        self.update_period_counts()

    def detect(self) -> None:
        path = self.win.recording.signal.filepath
        if path and self.win.needs_channel_choice():
            # No channel chosen yet (the question was cancelled): ask first.
            self.win.choose_channel(lambda _ch: self.detect())
            return
        if not path or not self.confirm_redetect():
            return
        self.btn_detect.setEnabled(False)
        self.win.refresh_primary()

        def _end() -> None:
            self.btn_detect.setEnabled(True)
            self.win.refresh_primary()
        self.win.run_job("Detect peaks", load_and_detect, path, self.params(),
                         on_done=self._detected, on_end=_end)

    def load_raw(self) -> None:
        """When a file is opened: its signal on the trace, as read from the
        file (SignalController.load_raw_only; Detect peaks filters and
        detects). Nothing is replaced if a signal arrived meanwhile (a
        restored session, a detection)."""
        path = self.win.recording.signal.filepath
        if not path:
            return
        from ecg.services.detection_service import load_raw
        self.win.run_job("Loading the signal", load_raw, path, self.params(),
                         on_done=self._raw_loaded)

    def _raw_loaded(self, bundle: dict) -> None:
        rec = self.win.recording
        s = rec.signal
        if s.filtered is not None or rec.detection.rpeaks_ok is not None:
            return
        if bundle.get("needs_fs"):
            self.ask_fs(bundle, self.load_raw)
            return
        fs = bundle["fs"]
        s.fs = fs
        s.fs_source = "file" if bundle["fs_from_file"] else "entered"
        s.raw = bundle["signal_raw"]
        s.raw_norm = bundle["signal_raw_norm"]
        s.gaps = bundle.get("gaps")
        s.time = np.arange(len(s.raw)) / fs
        # Each gap of missing samples: an automatic noisy region.
        rec.analysis.noise_regions = merge_gap_regions(
            rec.analysis.noise_regions, gap_noise_regions(s.gaps, fs, len(s.raw)))
        s.crop = bundle.get("signal_crop")
        s.markers = bundle.get("markers") or {}
        s.marker_codes = bundle.get("marker_codes") or {}
        s.channel = bundle.get("detected_ch")
        s.inverted = False
        self.seg_trace.buttons[1].setChecked(True)      # what is shown: the raw signal
        self.seg_trace.buttons[0].setChecked(False)
        self.plot.set_signal(s.raw_norm, fs, s.time)
        self.plot.set_noise_regions(rec.analysis.noise_regions)
        self.plot.set_annotations(rec.analysis.annotations)
        self.win.update_file_label()
        gap_note = gaps_status(s.gaps, fs)
        if gap_note:
            log.warning("%s: %s", s.filepath, gap_note)
            self.update_period_counts()
        auto_note, self.win._auto_channel_note = getattr(self.win, "_auto_channel_note", ""), ""
        self.win.set_status(
            (f"{gap_note} · " if gap_note else "")
            + (f"{auto_note} · " if auto_note else "")
            + f"{Path(s.filepath).name}: {bundle['dur_s']:,.0f} s at {fs:g} Hz "
            "(raw signal) — click Detect peaks", warn=bool(gap_note))

    def confirm_redetect(self) -> bool:
        """A new detection starts from the detector's peaks: the peaks
        excluded and added by hand, and the Undo history, are dropped. Asked
        first when there are any (True: go on)."""
        d = self.win.recording.detection
        n_excl, n_add = len(d.manual_excluded), len(d.manual_added)
        if not (n_excl or n_add):
            return True
        parts = [f"{n} {what}" for n, what in ((n_excl, "excluded"), (n_add, "added"))
                 if n]
        B = QtWidgets.QMessageBox.StandardButton
        box = QtWidgets.QMessageBox(
            QtWidgets.QMessageBox.Icon.Question, "Detect the peaks again",
            f"Detecting again replaces the peaks edited by hand ({' and '.join(parts)}) "
            "with the detector's, and clears Undo.", B.Cancel, self)
        box.addButton("Detect again", QtWidgets.QMessageBox.ButtonRole.DestructiveRole)
        box.setDefaultButton(B.Cancel)
        box.exec()
        clicked = box.clickedButton()
        return clicked is not None and box.buttonRole(clicked) == \
            QtWidgets.QMessageBox.ButtonRole.DestructiveRole

    def _detected(self, bundle: dict) -> None:
        """SignalController.on_preview_done's state writes, on the main thread."""
        rec = self.win.recording
        s, d = rec.signal, rec.detection
        if bundle.get("needs_fs"):
            self.ask_fs(bundle, self.detect)
            return
        fs = bundle["fs"]
        s.fs = fs
        s.fs_source = "file" if bundle["fs_from_file"] else "entered"
        s.raw = bundle["signal_raw"]
        s.raw_norm = bundle["signal_raw_norm"]
        s.filtered = bundle["signal_flt"]
        s.gaps = bundle.get("gaps")
        s.time = np.arange(len(bundle["signal_raw"])) / fs
        # The crop may have changed: the automatic regions follow the gaps,
        # the ones marked by hand stay.
        rec.analysis.noise_regions = merge_gap_regions(
            rec.analysis.noise_regions,
            gap_noise_regions(s.gaps, fs, len(bundle["signal_raw"])))
        s.no_filter_mode = bundle["no_filter_mode"]
        s.filter_text = bundle.get("filter_text")
        s.prepare_params = bundle.get("prepare_params")
        s.crop = bundle.get("signal_crop")
        s.inverted = bundle.get("inverted", False)
        s.channel = bundle.get("detected_ch")
        s.markers = bundle.get("markers") or {}
        s.marker_codes = bundle.get("marker_codes") or {}
        d.all_candidates = bundle["all_cands"]
        d.all_prominences = bundle["all_proms"]
        d.rpeaks_ok = bundle["rpeaks_ok"]
        d.rpeaks_rej = bundle["rpeaks_rej"]
        d.thresh_amp = bundle["thresh_amp"]
        d.manual_excluded.clear()
        d.manual_added.clear()
        d.edit_undo.clear()
        d.edit_redo.clear()
        self._clear_agreement()
        rec.analysis.results = None
        self.reset_analysis_window(quiet=True)
        self.btn_edit.setEnabled(True)
        self.btn_agreement.setEnabled(True)
        self.btn_mark_noise.setEnabled(True)
        self.btn_review.setEnabled(True)
        self._update_undo_buttons()
        self.seg_trace.buttons[0].setChecked(True)      # the filtered signal now
        self.seg_trace.buttons[1].setChecked(False)
        self.plot.set_signal(s.filtered, fs, s.time)
        self.plot.set_noise_regions(rec.analysis.noise_regions)
        self.plot.set_annotations(rec.analysis.annotations)
        self._show_peaks()
        self.win.peaks_changed()
        self.win.update_file_label()
        self.update_polarity_hint()
        warning = bundle.get("detector_warning")
        n_stim = bundle.get("n_stim_artifacts")
        stim_note = ""
        if n_stim is not None:
            from ecg.core.stim_artifacts import stim_pulses
            if not bundle.get("no_filter_mode"):
                stim_note = "stimulation artifacts not removed (Filtering is on)"
            elif not len(stim_pulses(bundle.get("markers"))):
                stim_note = "no stimulation pulse in this file: no artifact removed"
            else:
                stim_note = f"{n_stim} stimulation artifact{'s' if n_stim != 1 else ''} removed"
        gap_note = gaps_status(s.gaps, fs)
        if gap_note:
            log.warning("%s: %s", s.filepath, gap_note)
            self.update_period_counts()
        text = warning or f"{len(d.rpeaks_ok):,} peaks detected · {s.filter_text or ''}"
        if stim_note and warning:
            text = f"{text} · {stim_note}"
        if gap_note:
            text = f"{gap_note} · {text}"
        self.win.set_status(text, warn=bool(warning or gap_note))

    def update_polarity_hint(self) -> None:
        """The Polarity chip, shown when the detection trace's R waves look
        negative (detection.looks_inverted), hidden otherwise."""
        s = self.win.recording.signal
        show = False
        if s.filtered is not None and s.fs:
            try:
                from ecg.core.detection import looks_inverted
                show = bool(looks_inverted(s.filtered, float(s.fs)))
            except Exception as exc:
                log.debug("polarity hint: %s", exc)
        self.btn_polarity.setVisible(show)
        color = theme.current().ORANGE
        self.btn_polarity.setStyleSheet(f"color: {theme.readable(color)}; border: 1px solid {color};")

    def invert_from_hint(self) -> None:
        """Polarity chip: flip Settings > Invert signal polarity and detect again."""
        chk = self.win.settings.chk_invert
        chk.setChecked(not chk.isChecked())
        self.btn_polarity.hide()
        self.win.set_status("Signal inverted (Settings > Invert signal polarity): "
                            "detecting again…", notice=False)
        self.detect()

    # ── threshold ───────────────────────────────────────────
    def apply_threshold(self) -> None:
        """DetectionController.run_detection: the peaks again from every
        candidate, with the hand edits and artifact removals still in effect."""
        rec = self.win.recording
        s, d = rec.signal, rec.detection
        if s.filtered is None or d.all_candidates is None or d.all_prominences is None:
            return
        arep = rec.analysis.artifact_report
        removed = arep.get("removed_samples") if isinstance(arep, dict) else None
        tol = max(1, int(round(BREAK_REDETECT_TOL_MS / 1000.0 * float(s.fs))))
        edits = apply_peak_edits(s.filtered, d.all_candidates, d.all_prominences,
                                 self.threshold(), s.fs, d.manual_excluded, d.manual_added,
                                 removed_samples=removed, previous_peaks=d.rpeaks_ok, tol=tol)
        d.rpeaks_manual_excl = edits.manual_excl
        d.rpeaks_manual_added = edits.manual_added
        if d.manual_added:
            d.manual_excluded -= d.manual_added
        d.rpeaks_ok, d.rpeaks_rej, d.thresh_amp = edits.accepted, edits.rejected, edits.thresh_amp
        self._show_peaks()
        self.win.peaks_changed()

    # ── editing by hand ─────────────────────────────────────
    def _edit_toggled(self, on: bool) -> None:
        if on and self.btn_mark_noise.isChecked():
            self.btn_mark_noise.setChecked(False)
        if on:
            self.plot.set_nav_mode("")
        self._sync_tools()

    def _nav_mode_changed(self, mode: str) -> None:
        """A zoom tool of the trace (Pan, Zoom) was chosen: its drags and
        clicks are the tool's, peak editing and noise marking stop."""
        if mode:
            self.btn_edit.setChecked(False)
            self.btn_mark_noise.setChecked(False)

    def _sync_tools(self) -> None:
        """One tool at a time (Edit peaks, Mark noise), its hint (orange, as
        the Tk title in edit mode), Free placement while editing peaks, and
        the edit preview only then."""
        noise, edit = self.btn_mark_noise.isChecked(), self.btn_edit.isChecked()
        self.chk_free.setVisible(edit)
        hint = ("Mark noise — drag over a noisy stretch to mark it · right click a noisy region "
                "to remove it" if noise else
                "EDIT — left click a peak: exclude / restore · right click: add / replace "
                "(the diamond shows where) · Ctrl+Z / Ctrl+Y" if edit else "")
        self.lbl_edit.setText(hint)
        self.lbl_edit.setVisible(bool(hint))
        self.lbl_edit.setStyleSheet(f"color: {theme.readable(theme.current().ORANGE)};" if hint else "")
        if not edit:
            self.plot.show_edit_preview(None)

    def _hovered(self, t: float) -> None:
        """Tk's edit preview: where a right click at the pointer would put a
        peak (the rules of the click itself, edit_at_click): cyan to add one,
        orange to replace or remove one."""
        if (not self.btn_edit.isChecked() or self.btn_mark_noise.isChecked()
                or not np.isfinite(t)):
            self.plot.show_edit_preview(None)
            return
        rec = self.win.recording
        s, d = rec.signal, rec.detection
        if s.filtered is None or d.rpeaks_ok is None or s.fs is None:
            self.plot.show_edit_preview(None)
            return
        t0, t1 = self.plot.window()
        edit = edit_at_click(s.filtered, s.fs, t, "right", t1 - t0, d.rpeaks_ok,
                             d.rpeaks_manual_excl, d.rpeaks_manual_added,
                             d.manual_excluded, d.manual_added,
                             free_placement=self.chk_free.isChecked())
        if edit.peak is None:
            self.plot.show_edit_preview(None)
        else:
            self.plot.show_edit_preview(edit.peak, edit.action)

    def _build_quality_panel(self) -> QtWidgets.QFrame:
        """The Signal quality card (ecg.core.quality): how much background
        noise, how many artifacts and possible missed beats, and where they
        are. It follows the peaks (_show_quality); only the auto-correction
        line follows the results (the shared figure code, through
        host._quality_vals["sq_artifact"])."""
        from ecg.qt.figure_host import StatusLabel
        host = self.win.figures
        sheet = QtWidgets.QFrame(objectName="Card")
        sheet.setFixedWidth(330)
        lay = QtWidgets.QVBoxLayout(sheet)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.setSpacing(8)
        title = QtWidgets.QLabel("Signal quality")
        from ecg.qt.widgets.shell import style_heading
        style_heading(title)
        lay.addWidget(title)
        grid = QtWidgets.QGridLayout()
        grid.setHorizontalSpacing(12)
        host._quality_vals = {}
        self._quality_subs: "dict[str, QtWidgets.QLabel]" = {}
        for i, (key, name, tip) in enumerate((
                ("sq_noise", "Background noise",
                 "What changes from one beat to the next between the waves, in % of the "
                 "R height (lower is better)"),
                ("sq_n_artifacts", "Artifacts",
                 "Deflections above half the R height between two beats, or R peaks of an "
                 "unusual height; less than 1 s apart = one"),
                ("sq_missed", "Missed beats?",
                 "RR longer than 1.6 times those around it: a beat not detected, or a true "
                 "pause. Their interval is left out of HRV."),
                ("sq_agree", "Detectors agree",
                 "Beats confirmed by at least one other detector, after Check agreement"))):
            lbl = QtWidgets.QLabel(name)
            lbl.setProperty("muted", True)
            val = StatusLabel("—")
            val.setStyleSheet("font-weight: 600;")
            val.setToolTip(tip)
            sub = QtWidgets.QLabel("")
            sub.setProperty("muted", True)
            sub.setWordWrap(True)
            cell = QtWidgets.QVBoxLayout()
            cell.setSpacing(0)
            cell.addWidget(lbl)
            row = QtWidgets.QHBoxLayout()
            row.setSpacing(6)
            row.addWidget(val)
            row.addWidget(sub, 1)
            cell.addLayout(row)
            grid.addLayout(cell, i // 2, i % 2)
            host._quality_vals[key] = val
            self._quality_subs[key] = sub
        lay.addLayout(grid)
        auto = QtWidgets.QHBoxLayout()
        cap = QtWidgets.QLabel("Auto-corrected")
        cap.setProperty("muted", True)
        auto.addWidget(cap)
        val = StatusLabel("—")
        val.setWordWrap(True)
        auto.addWidget(val, 1)
        host._quality_vals["sq_artifact"] = val
        lay.addLayout(auto)
        # Where to look: a click shows the place on the trace (artifacts are
        # shaded there).
        self.lbl_places = QtWidgets.QLabel(PLACES_TITLE)
        self.lbl_places.setProperty("muted", True)
        lay.addWidget(self.lbl_places)
        self.list_places = QtWidgets.QListWidget()
        self.list_places.setToolTip("Click a place to see it on the trace")
        self.list_places.itemClicked.connect(self._show_place)
        self.list_places.currentRowChanged.connect(lambda _r: self._show_place())
        lay.addWidget(self.list_places, 1)
        self._places: tuple = ()
        self._places_of: Any = None
        btns = QtWidgets.QHBoxLayout()
        self.btn_review.setText("Review artifacts…")
        btns.addWidget(self.btn_review)
        btns.addWidget(self.btn_agreement)
        lay.addLayout(btns)
        self.chk_autocorrect = QtWidgets.QCheckBox("Auto-correct artifacts on Analyze")
        self.chk_autocorrect.setToolTip("The same switch as in Settings…")
        lay.addWidget(self.chk_autocorrect)
        return sheet

    def _show_place(self, _item: Any = None) -> None:
        """The place picked in the list, centred on the trace."""
        row = self.list_places.currentRow()
        if 0 <= row < len(self._places):
            p = self._places[row]
            self.plot.show_time((p.t_start + p.t_end) / 2)

    def _fill_places(self, q: Any) -> None:
        """List the places of *q* (ecg.core.quality.Quality), in time order,
        and shade its artifacts on the trace."""
        if q is self._places_of:
            return
        self._places_of = q
        self._places = tuple(q.places) if q is not None else ()
        box = self.list_places
        box.blockSignals(True)
        box.clear()
        warn = QtGui.QColor(theme.current().ORANGE)
        for p in self._places:
            long_ = p.kind == ARTIFACT and p.t_end - p.t_start >= 1.0
            when = f"{p.t_start:.1f}–{p.t_end:.1f} s" if long_ else f"{p.t_start:.1f} s"
            item = QtWidgets.QListWidgetItem(
                f"{when}   {'artifact' if p.kind == ARTIFACT else 'missed beat?'}")
            if p.kind != ARTIFACT:
                item.setForeground(warn)
            box.addItem(item)
        box.blockSignals(False)
        self.lbl_places.setText(f"{PLACES_TITLE} ({len(self._places)})" if self._places
                                else (f"{PLACES_TITLE}: none" if q is not None else PLACES_TITLE))
        self.plot.set_quality_places([(p.t_start, p.t_end) for p in self._places
                                      if p.kind == ARTIFACT])

    def _show_quality(self) -> None:
        """What follows the peaks rather than the results: noise, artifacts
        and possible missed beats (noisy regions left out), the last Check
        agreement while still on these peaks."""
        rec = self.win.recording
        s, d = rec.signal, rec.detection
        q = (signal_quality(s.filtered, d.rpeaks_ok, s.fs, rec.analysis.noise_regions)
             if s.filtered is not None and d.rpeaks_ok is not None else None)
        d.sig_quality = q
        vals, subs = self.win.figures._quality_vals, self._quality_subs
        if q is None:
            rows = [(k, "—", "", False) for k in ("sq_noise", "sq_n_artifacts", "sq_missed")]
        else:
            left_out = 100.0 * (1.0 - q.coverage)
            note = f"{left_out:.1f} % left out" if left_out >= 0.05 else ""
            rows = [("sq_noise", f"{q.noise_pct:.1f} %", "of R height", False),
                    ("sq_n_artifacts", f"{q.n_artifacts}",
                     " · ".join(x for x in (f"{q.artifact_s:.1f} s" if q.n_artifacts else "",
                                            note) if x), False),
                    ("sq_missed", f"{q.n_missed}", "", bool(q.n_missed))]
        for key, text, sub, warn in rows:
            vals[key].setText(text)
            vals[key].setProperty("warn", warn)
            vals[key].style().unpolish(vals[key])
            vals[key].style().polish(vals[key])
            subs[key].setText(sub)
        rp = d.rpeaks_ok
        agree = "—"
        same = self.win.figures.analysis_ctrl._same_peaks
        if d.agreement_pct is not None and rp is not None and same(d.agreement_peaks, rp):
            agree = f"{d.agreement_pct:.1f} %"
        vals["sq_agree"].setText(agree)
        subs["sq_agree"].setText("run Check agreement" if agree == "—" and rp is not None
                                 and len(rp) else "beats confirmed" if agree != "—" else "")
        self._fill_places(q)
        self.lbl_quality.setText(
            "Quality —" if q is None else
            f"Noise {q.noise_pct:.1f} % · {plural(q.n_artifacts, 'artifact')} · "
            f"{plural(q.n_missed, 'possible missed beat')}")

    def link_settings(self, st) -> None:
        """Min / Max RR on the bar and the auto-correct switch of the quality
        panel are the Settings dialog's own values, kept in step both ways."""
        pairs = ((self.sp_minrr_bar, st.sp_minrr), (self.sp_maxrr_bar, st.sp_maxrr))
        for mine, theirs in pairs:
            mine.setValue(theirs.value())
            mine.valueChanged.connect(lambda v, t=theirs: t.value() != v and t.setValue(v))
            theirs.valueChanged.connect(lambda v, m=mine: m.value() != v and m.setValue(v))
        self.chk_autocorrect.setChecked(st.chk_artifact.isChecked())
        self.chk_autocorrect.toggled.connect(
            lambda on: st.chk_artifact.isChecked() != on and st.chk_artifact.setChecked(on))
        st.chk_artifact.toggled.connect(
            lambda on: self.chk_autocorrect.isChecked() != on and self.chk_autocorrect.setChecked(on))

    def refresh_to_check(self) -> None:
        """How many beats the tachogram flagged (after Analyze)."""
        spikes = self.win.figures.ui.rr_spike_times
        k = (0 if spikes is None or self.win.recording.analysis.results is None
             else len(spikes))
        self.lbl_to_check.setText(f"Flagged beats: {k}" if k else "Flagged beats")

    def _show_trace(self) -> None:
        """Filtered or raw on the trace (display only: the peaks stay those
        found on the filtered signal), the view kept."""
        s = self.win.recording.signal
        raw = self.seg_trace.buttons[1].isChecked()
        self.seg_trace.buttons[0].setChecked(not raw)
        sig = s.raw_norm if raw and s.raw_norm is not None else s.filtered
        if sig is None:                       # before Detect peaks: only the raw one
            sig = s.raw_norm
        if sig is None or s.fs is None:
            return
        t0, t1 = self.plot.window()
        self.plot.set_signal(sig, s.fs, s.time)
        self.plot.set_noise_regions(self.win.recording.analysis.noise_regions)
        self.plot.set_annotations(self.win.recording.analysis.annotations)
        self._show_peaks()
        self.plot.set_window(t0, t1)

    def _paint_legend(self, p) -> None:
        """The trace's legend: the marks as drawn."""
        from PySide6 import QtGui
        for kind, label in self._legend_icons:
            pix = QtGui.QPixmap(28, 28)
            pix.setDevicePixelRatio(2)
            pix.fill(QtCore.Qt.GlobalColor.transparent)
            painter = QtGui.QPainter(pix)
            painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
            if kind == "peak":
                painter.setBrush(QtGui.QColor(p.plot_rpeak))
                painter.setPen(QtCore.Qt.PenStyle.NoPen)
                painter.drawEllipse(QtCore.QRectF(3, 3, 8, 8))
            elif kind == "rejected":
                c = QtGui.QColor(p.LIGHT)
                c.setAlpha(128)
                painter.setBrush(c)
                painter.setPen(QtCore.Qt.PenStyle.NoPen)
                painter.drawEllipse(QtCore.QRectF(4, 4, 6, 6))
            elif kind == "excluded":
                painter.setPen(QtGui.QPen(QtGui.QColor(p.RED), 2.2))
                painter.drawLine(QtCore.QPointF(3, 3), QtCore.QPointF(11, 11))
                painter.drawLine(QtCore.QPointF(11, 3), QtCore.QPointF(3, 11))
            elif kind == "added":
                from ecg.qt.widgets.ecg_plot import ADD_COLOR, ADD_EDGE
                import math
                pts = [QtCore.QPointF(7 + (6.5 if i % 2 == 0 else 2.7)
                                      * math.sin(i * math.pi / 5),
                                      7.5 - (6.5 if i % 2 == 0 else 2.7)
                                      * math.cos(i * math.pi / 5)) for i in range(10)]
                painter.setBrush(QtGui.QColor(ADD_COLOR))
                painter.setPen(QtGui.QPen(QtGui.QColor(ADD_EDGE), 1.0))
                painter.drawPolygon(QtGui.QPolygonF(pts))
            elif kind == "check":
                pen = QtGui.QPen(QtGui.QColor("#FF9800"), 1.6)
                painter.setPen(pen)
                painter.drawEllipse(QtCore.QRectF(2, 2, 10, 10))
            else:
                c = QtGui.QColor(p.ORANGE)
                c.setAlpha(80)
                painter.setBrush(c)
                painter.setPen(QtCore.Qt.PenStyle.NoPen)
                painter.drawRoundedRect(QtCore.QRectF(0, 3, 14, 8), 2, 2)
            painter.end()
            label.setPixmap(pix)

    def set_view_width(self, width: float) -> None:
        """Show *width* seconds from the start of the current view."""
        if self.win.recording.signal.time is None:
            return
        t0, _t1 = self.plot.window()
        start = max(0.0, min(self._end() - width, t0))
        self.plot.set_window(start, start + width)

    def _view_moved(self, _t0: float = 0.0, _t1: float = 0.0) -> None:
        if not self._view_timer.isActive():
            self._view_timer.start()

    def _view_readouts(self) -> None:
        """The view's time span, its length among the presets, and the heart
        rate of the beats in view."""
        t0, t1 = self.plot.window()
        self.lbl_view.setText(f"{t0:.2f} – {t1:.2f} s")
        width = t1 - t0
        for b, w in zip(self.seg_window.buttons, WINDOW_PRESETS_S):
            b.setChecked(abs(width - w) < 0.01 * w)
        self._show_hr()

    def _show_hr(self) -> None:
        stats = self.plot.hr_stats()
        if stats is None:
            self.lbl_hr.setText("—")
            self.lbl_hr_range.setText("median in view")
        else:
            med, lo, hi = stats
            self.lbl_hr.setText(f"{med:.0f}")
            self.lbl_hr_range.setText(f"median in view · {lo:.0f}–{hi:.0f}")
        hr = (self.win.recording.analysis.results or {}).get("hr") or {}
        mean = hr.get("mean")
        if mean is not None and np.isfinite(mean):
            self.lbl_hr_whole.setText(f"Recording mean {mean:.0f}")
            self.lbl_hr_whole.setToolTip("Mean heart rate of the analysis window (Analyze)")
        else:
            m = self.plot.mean_hr()
            self.lbl_hr_whole.setText(f"Recording mean ≈ {m:.0f}" if m else "")
            self.lbl_hr_whole.setToolTip("Mean of the beat-to-beat heart rate; Analyze gives "
                                         "the value on the valid intervals")

    def _sync_more_menu(self) -> None:
        """The More menu's entries follow their buttons (enabled or not)."""
        for key, btn in (("clear", self.btn_clear_edits), ("review", self.btn_review),
                         ("annotations", self.btn_annotations), ("noise", self.btn_noise)):
            act = self._more_actions[key]
            act.setText(btn.text())
            act.setEnabled(btn.isEnabled())

    # ── Mark noise (DetectionController.toggle_noise_mode / _noise_press /
    #    on_detail_release) ──────────────────────────────────
    NOISE_MIN_S = 0.05          # a shorter drag is a click, not a region

    def _mark_noise_toggled(self, on: bool) -> None:
        self.plot.span_mode = on
        if on:
            if self.btn_edit.isChecked():
                self.btn_edit.setChecked(False)
            self.plot.set_nav_mode("")
            self.win.set_status("Mark noise: drag over a noisy stretch to leave its RR "
                                "intervals out of HR / HRV; right click a noisy region to "
                                "remove it.")
        else:
            self.win.set_status("Mark noise off.")
        self._sync_tools()

    def _noise_drawn(self, a: float, b: float) -> None:
        s = self.win.recording.signal
        if s.fs and s.filtered is not None:
            b = min(b, len(s.filtered) / float(s.fs))
        a = max(a, 0.0)
        if b - a < self.NOISE_MIN_S:
            return
        self.push_noise_undo()
        regions = self.win.recording.analysis.noise_regions
        regions.append({"t_start": round(a, 3), "t_end": round(b, 3), "note": ""})
        regions.sort(key=lambda r: float(r["t_start"]))
        self.win.session_dirty = True
        self.noise_changed()
        self.win.set_status(f"Noisy region {a:.2f}–{b:.2f} s marked: its RR intervals are left "
                            "out of HR / HRV at the next Analyze (Ctrl+Z to undo).")

    def _noise_click(self, t: float, button: str) -> None:
        if button != "right":
            return
        regions = self.win.recording.analysis.noise_regions
        hit = [i for i, r in enumerate(regions) if float(r["t_start"]) <= t <= float(r["t_end"])]
        if hit:
            self.push_noise_undo()
            for i in reversed(hit):
                del regions[i]
            self.win.session_dirty = True
            self.noise_changed()
            self.win.set_status(f"Noisy region at {t:.2f} s removed.")

    def _clicked(self, t: float, button: str) -> None:
        """A click on the trace in edit mode (DetectionController.on_detail_click)."""
        if self.btn_mark_noise.isChecked():
            self._noise_click(t, button)
            return
        if not self.btn_edit.isChecked():
            return
        self._edit_at(t, button)

    def key_edit(self, button: str) -> None:
        """The peak edits from the keyboard (WCAG 2.1.1), on the beat at the
        centre of the view -- where ‹ › and [ ] put a flagged beat: Delete
        as a left click (exclude / restore that peak), Insert as a right
        click (add a peak there). Undone with Ctrl+Z as any edit."""
        rec = self.win.recording
        if rec.signal.filtered is None or rec.detection.rpeaks_ok is None:
            self.win.set_status("Detect peaks first: the keys edit the detected peaks.")
            return
        t0, t1 = self.plot.window()
        if not self._edit_at((t0 + t1) / 2, button):
            self.win.set_status("No peak near the centre of the view: centre one with "
                                "[ ] or ‹ › first.", warn=True, notice=False)

    def _edit_at(self, t: float, button: str) -> bool:
        """The edit a *button* click at *t* makes (False: none)."""
        rec = self.win.recording
        s, d = rec.signal, rec.detection
        if s.filtered is None:
            return False
        t0, t1 = self.plot.window()
        edit = edit_at_click(s.filtered, s.fs, t, button, t1 - t0, d.rpeaks_ok,
                             d.rpeaks_manual_excl, d.rpeaks_manual_added,
                             d.manual_excluded, d.manual_added,
                             free_placement=self.chk_free.isChecked())
        if not edit.changes_peaks:
            return False                # not near a peak: nothing changes, results kept
        self._drop_results()
        self.mark_peaks_edited()
        push_undo(d.edit_undo, d.edit_redo, d.manual_excluded, d.manual_added)
        apply_click_edit(edit, d.manual_excluded, d.manual_added)
        self.apply_threshold()
        self._update_undo_buttons()
        self._hovered(t)                     # the preview for the peaks as they are now
        fs, n_ok = s.fs, len(d.rpeaks_ok)
        text = {
            "add_free": f"[Free] Added peak at {(edit.peak or 0) / fs:.3f} s",
            "remove_added": f"Removed manually added peak at {t:.3f} s",
            "replace": f"Replaced peak {(edit.old_peak or 0) / fs:.3f} s → "
                       f"{(edit.peak or 0) / fs:.3f} s ({(edit.distance or 0) / fs * 1000:.1f} ms apart)",
            "add": f"Added peak at {(edit.peak or 0) / fs:.3f} s (snapped to local max)",
        }.get(edit.action, f"Manual exclusions: {len(d.manual_excluded)}")
        self.win.set_status(f"{text}  |  Accepted: {n_ok}  — click Analyze to refresh HRV.",
                            warn=True, notice=False)        # a routine note: no notice
        return True

    def mark_peaks_edited(self) -> None:
        """DetectionController.mark_peaks_edited: the time of a hand change."""
        import datetime as dt
        self.win.figures.ui.peaks_edited_at = dt.datetime.now().isoformat(timespec="seconds")

    def undo(self) -> None:
        self._undo_redo(redo=False)

    def redo(self) -> None:
        self._undo_redo(redo=True)

    # A noisy-region change is an entry of its own on the same undo stack:
    # ("noise", the regions before it). Undoing it puts the regions back
    # without detecting the peaks again (they did not change).
    NOISE_ENTRY = "noise"

    def _noise_snapshot(self) -> tuple:
        return (self.NOISE_ENTRY,
                tuple(dict(r) for r in self.win.recording.analysis.noise_regions))

    def push_noise_undo(self) -> None:
        """Snapshot the noisy regions before one is added or removed."""
        from ecg.core.peak_editing import UNDO_LIMIT
        d = self.win.recording.detection
        d.edit_undo.append(self._noise_snapshot())
        if len(d.edit_undo) > UNDO_LIMIT:
            d.edit_undo.pop(0)
        d.edit_redo.clear()
        self._update_undo_buttons()

    def _undo_redo(self, redo: bool) -> None:
        d = self.win.recording.detection
        src, dst = (d.edit_redo, d.edit_undo) if redo else (d.edit_undo, d.edit_redo)
        if src and src[-1][0] == self.NOISE_ENTRY:
            dst.append(self._noise_snapshot())
            a = self.win.recording.analysis
            a.noise_regions[:] = [dict(r) for r in src.pop()[1]]
            self.win.session_dirty = True
            self.noise_changed()
            self._update_undo_buttons()
            self.win.set_status(f"{'Redone' if redo else 'Undone'} the last noisy-region "
                                f"change ({len(a.noise_regions)} noisy region(s))",
                                warn=True, notice=False)
            return
        sets = undo_redo(src, dst, d.manual_excluded, d.manual_added)
        if sets is None:
            self.win.set_status("Nothing to redo." if redo else "Nothing to undo.")
            return
        d.manual_excluded, d.manual_added = sets
        self.mark_peaks_edited()
        self._drop_results()
        self.apply_threshold()
        self._update_undo_buttons()
        self.win.set_status(f"Redone ({len(d.edit_redo)} remaining)" if redo else
                            f"Undone ({len(d.edit_undo) or 'none'} left) — Ctrl+Y to redo",
                            warn=True, notice=False)

    def _update_undo_buttons(self) -> None:
        d = self.win.recording.detection
        self.btn_undo.setEnabled(bool(d.edit_undo))
        self.btn_redo.setEnabled(bool(d.edit_redo))
        if hasattr(self.win, "btn_undo_top"):
            self.win.refresh_primary()

    def _drop_results(self) -> None:
        """A peak change makes the analysis results stale: they are dropped
        (DetectionController._invalidate_stale_results)."""
        a = self.win.recording.analysis
        a.results = None
        a.autonomic_result = None

    # ── analysis window ─────────────────────────────────────
    def _say_window(self, text: str, color: "str | None" = None) -> None:
        self.lbl_window.setText(text or "whole signal")
        self.lbl_window.setStyleSheet(f"color: {theme.readable(color)};" if color else "")

    def show_window_in_entries(self) -> None:
        """The entries say the applied window (empty = signal start / end)."""
        a = self.win.recording.analysis
        for ed, v in ((self.ed_win0, a.t_start), (self.ed_win1, a.t_end)):
            ed.setText(f"{v:g}" if v and v > 0 else "")

    def apply_analysis_window(self) -> None:
        """SignalController.apply_analysis_window: stored for the next
        Analyze, with the peaks inside it counted (nothing recomputed)."""
        from ecg.qt import theme
        p = theme.current()
        rec = self.win.recording
        s, d, a = rec.signal, rec.detection, rec.analysis
        try:
            t0_raw, t1_raw = self.ed_win0.text().strip(), self.ed_win1.text().strip()
            t0 = float(t0_raw) if t0_raw else 0.0
            t1 = float(t1_raw) if t1_raw else 0.0
        except ValueError:
            self.win.set_status("Invalid window — enter numeric values.", warn=True)
            return
        if t1 > 0 and t0 >= t1:
            self.win.set_status("Start bound must be less than the end bound.", warn=True)
            return
        if s.time is not None and t1 > float(s.time[-1]) + 0.1:
            self.win.set_status(f"End bound exceeds the signal duration ({s.time[-1]:.1f} s).",
                                warn=True)
        a.t_start, a.t_end = t0, t1
        if d.rpeaks_ok is not None and s.fs is not None:
            fs = s.fs
            t_end_eff = float(s.time[-1]) if (s.time is not None and t1 == 0) else t1
            mask = d.rpeaks_ok / fs >= t0
            if t1 > 0:
                mask &= d.rpeaks_ok / fs <= t1
            n = int(mask.sum())
            dur = (t_end_eff - t0) if t1 > 0 else (float(s.time[-1]) - t0
                                                   if s.time is not None else 0)
            text = (f"✓  {n} peaks  ·  {t0:.1f} s → {t_end_eff:.1f} s  ({dur:.1f} s)"
                    if t0 > 0 or t1 > 0 else f"✓  {n} peaks  ·  full signal")
            self._say_window(text, p.GREEN if n >= 5 else p.ORANGE)
        else:
            self._say_window("✓  Window applied — run analysis")
        self.win.session_dirty = True
        self.win.set_status("Analysis window updated — click Analyze to refresh.")
        self.win.figures.analysis_ctrl.refresh_autonomic_status()

    def reset_analysis_window(self, quiet: bool = False) -> None:
        """SignalController.reset_analysis_window: the full signal."""
        rec = self.win.recording
        a, d, s = rec.analysis, rec.detection, rec.signal
        a.t_start = a.t_end = 0.0
        self.show_window_in_entries()
        if d.rpeaks_ok is not None:
            dur = float(s.time[-1]) if s.time is not None else 0.0
            self._say_window(f"Full signal  ·  {len(d.rpeaks_ok)} peaks  ·  {dur:.1f} s")
        else:
            self._say_window("")
        if not quiet:
            self.win.set_status("Analysis window reset — full signal.")
            self.win.figures.analysis_ctrl.refresh_autonomic_status()

    # ── navigation ──────────────────────────────────────────
    def _view_width(self) -> float:
        t0, t1 = self.plot.window()
        return max(t1 - t0, 0.1)

    def _end(self) -> float:
        time = self.win.recording.signal.time
        return float(time[-1]) if time is not None and len(time) else 0.0

    def page(self, direction: int) -> None:
        """One view width back (-1) or on (+1)."""
        t0, t1 = self.plot.window()
        self.go_to(t0 + direction * (t1 - t0))

    def go_to(self, t: float) -> None:
        """Go to (Tk's nav_goto): the view starts at *t* (kept inside
        the recording), its width kept."""
        if self.win.recording.signal.time is None:
            return
        width = self._view_width()
        start = max(0.0, min(self._end() - width, float(t)))
        self.plot.set_window(start, start + width)

    def center_on(self, t: float) -> None:
        """The view centred on *t*, its width kept, on this tab."""
        width = self._view_width()
        start = max(0.0, min(float(t) - width / 2, max(0.0, self._end() - width)))
        self.win.tabs.setCurrentWidget(self)
        self.plot.set_window(start, start + width)

    def step_spike(self, direction: int) -> None:
        """Tk's step_spike: the next / previous beat flagged
        on the tachogram (ui.rr_spike_times), from the centre of the view."""
        import numpy as np
        spikes = self.win.figures.ui.rr_spike_times
        if spikes is None or len(spikes) == 0 or self.win.recording.signal.time is None:
            self.win.set_status("No suspicious beats to step through — run Analyze first")
            return
        spikes = np.asarray(spikes, dtype=float)
        t0, t1 = self.plot.window()
        cur = (t0 + t1) / 2
        later, earlier = spikes[spikes > cur + 1e-6], spikes[spikes < cur - 1e-6]
        if direction > 0:
            t_nav = float(later.min()) if len(later) else float(spikes.min())
        else:
            t_nav = float(earlier.max()) if len(earlier) else float(spikes.max())
        self.center_on(t_nav)
        self.win.set_status(f"Navigation → spike at {t_nav:.3f} s")

    def clear_edits(self) -> None:
        """DetectionController.clear_manual_exclusions (undoable)."""
        import numpy as np
        d = self.win.recording.detection
        if not d.manual_excluded and not d.manual_added:
            return
        push_undo(d.edit_undo, d.edit_redo, d.manual_excluded, d.manual_added)
        n_excl, n_added = len(d.manual_excluded), len(d.manual_added)
        d.manual_excluded.clear()
        d.manual_added.clear()
        self._drop_results()
        self.mark_peaks_edited()
        d.rpeaks_manual_excl = np.array([], dtype=int)
        d.rpeaks_manual_added = np.array([], dtype=int)
        self.apply_threshold()
        self._update_undo_buttons()
        self.win.set_status(f"Manual edits cleared — {n_excl} exclusion(s), {n_added} "
                            "addition(s) removed.")

    # ── Check agreement ─────────────────────────────────────
    def _clear_agreement(self) -> None:
        """A new detection drops the last check (SignalController's reset)."""
        d = self.win.recording.detection
        d.agreement_disagree_samples = None
        d.agreement_summary = ""
        d.agreement_pct = None
        d.agreement_peaks = None
        self.lbl_agreement.setText("")
        self.plot.set_unconfirmed(None)

    def check_agreement(self) -> None:
        """DetectionController.check_method_agreement: the other detectors
        in a background job (ecg.services.agreement_service), then the
        report and the unconfirmed beats circled on the trace."""
        from ecg.services.agreement_service import method_agreement
        rec = self.win.recording
        s, d = rec.signal, rec.detection
        if s.filtered is None or d.rpeaks_ok is None or len(d.rpeaks_ok) == 0:
            QtWidgets.QMessageBox.warning(self, "Not ready", "Click Detect peaks first.")
            return
        sig, fs, primary = s.filtered, s.fs, d.rpeaks_ok.copy()
        host = self.win.figures
        min_rr_ms = host._safe_float(host.ent_minrr, MouseECG.MIN_RR_MS)
        active = self.cb_method.currentText().lower()
        self.btn_agreement.setEnabled(False)
        self.lbl_agreement.setProperty("warn", True)
        self.lbl_agreement.setText("Running other detectors…")
        self.win.run_job("Check agreement",
                         lambda progress_cb=None: method_agreement(sig, fs, primary,
                                                                   min_rr_ms, active),
                         on_done=lambda r: self._agreement_done(r, primary, fs),
                         on_end=lambda: self.btn_agreement.setEnabled(True))

    def _agreement_done(self, result: dict, primary, fs: float) -> None:
        from ecg.qt.dialogs.agreement_dialog import AgreementDialog, agreement_color
        from ecg.services.agreement_service import agreement_summary
        d = self.win.recording.detection
        if d.rpeaks_ok is None:
            return
        lbl = self.lbl_agreement
        if not result.get("ok"):
            reason = "; ".join(result.get("methods_skipped", [])) or "no other methods available"
            lbl.setText(f"Agreement check: {reason}")
            self.win.set_status(f"Cross-method agreement: {reason}", warn=True)
            return
        summary, pct = agreement_summary(result)
        d.agreement_disagree_samples = result["disagree_samples"]
        d.agreement_summary = summary
        d.agreement_pct = pct
        d.agreement_peaks = primary
        lbl.setProperty("warn", False)
        lbl.setStyleSheet(f"color: {theme.readable(agreement_color(result['n_disagree'], pct))};")
        lbl.setText(summary)
        skipped = result.get("methods_skipped", [])
        note = ("  ·  skipped: " + ", ".join(skipped)) if skipped else ""
        self.win.set_status(f"Cross-method agreement done — {summary}{note}")
        self.plot.set_unconfirmed(d.agreement_disagree_samples)
        self.agreement_dialog = AgreementDialog(self.win, result, fs)
        self.agreement_dialog.show()

    def _review(self) -> None:
        from ecg.qt.dialogs.artifact_review import review_artifacts
        review_artifacts(self.win)

    # ── annotations and noisy regions ───────────────────────
    def update_period_counts(self) -> None:
        a = self.win.recording.analysis
        n_ann, n_noise = len(a.annotations or []), len(a.noise_regions or [])
        self.btn_annotations.setText(f"Annotations ({n_ann})" if n_ann else "Annotations")
        self.btn_noise.setText(f"Noisy regions ({n_noise})" if n_noise else "Noisy regions")

    def open_periods(self, kind: str) -> None:
        from ecg.qt.dialogs.periods_dialog import PeriodsManager
        changed = self.annotations_changed if kind == "annotation" else self.noise_changed
        PeriodsManager(self.win, kind, changed).exec()

    def annotations_changed(self) -> None:
        """ECGApp._update_ann_count: drawn here and on the Autonomic, Epochs
        and Sliding plots (no-op without a result)."""
        self.plot.set_annotations(self.win.recording.analysis.annotations)
        self.update_period_counts()
        ctl = self.win.figures.analysis_ctrl
        ctl.redraw_autonomic_plot()
        ctl.redraw_windowed_plots()
        self.win.figures.event_ctrl.on_annotations_changed()
        self.win.compare.fill_markers()       # Stim from lists the annotations

    def noise_changed(self) -> None:
        """ECGApp._noise_regions_changed: drawn and counted; HR / HRV leave
        their RR intervals out from the next Analyze."""
        self.plot.set_noise_regions(self.win.recording.analysis.noise_regions)
        self.update_period_counts()
        if self.win.recording.detection.rpeaks_ok is not None:
            self._show_peaks()      # the quality score leaves the regions out
        if self.win.recording.analysis.results is not None:
            self.win.set_status("Noisy regions changed — click Analyze to update the results.",
                                warn=True)

    def refresh(self) -> None:
        """Redraw the peaks after the model changed (e.g. Analyze's artifact
        correction)."""
        self._show_peaks()

    def _strip_toggled(self, on: bool) -> None:
        self.win.figures.ui.rrhr_strip_visible = bool(on)
        self.plot.set_strip_visible(on)

    def _show_peaks(self) -> None:
        rec = self.win.recording
        d = rec.detection
        # As the Tk detail view: the accepted peaks paler when the detection
        # was less sure of them, the beats the artifact review removed, the
        # threshold line.
        alpha = (self.win.figures.plot_ctrl.accepted_peak_alpha()
                 if d.rpeaks_ok is not None and len(d.rpeaks_ok) else None)
        self.plot.set_peaks(d.rpeaks_ok, d.rpeaks_rej, d.rpeaks_manual_excl, d.rpeaks_manual_added,
                            accepted_alpha=alpha)
        removed: dict = {}
        for c in rec.analysis.artifact_candidates or []:
            if c.get("decision") == "remove" and c.get("type") in ("nonphysio", "ectopic",
                                                                   "duplicate"):
                removed.setdefault(c["type"], []).append(int(c["sample"]))
        self.plot.set_artifacts({k: np.asarray(v, dtype=np.int64) for k, v in removed.items()})
        self.plot.set_threshold(d.thresh_amp if d.rpeaks_ok is not None else None)
        self.plot.set_beats(d.rpeaks_ok)
        n = 0 if d.rpeaks_ok is None else len(d.rpeaks_ok)
        self.lbl_peaks.setText(f"Peaks: {n:,}")
        self._show_quality()
        self.btn_review_link.setEnabled(self.btn_review.isEnabled())
        self.refresh_to_check()
        self._show_summary(n)
        self._show_hr()
        # The amplitude itself is a detail: in the tooltip, not on the bar.
        self.lbl_thr.setText("× median R")
        tip = (f"{self.threshold():.2f} × the median R-peak height = {d.thresh_amp:.2f} in "
               "normalised signal units")
        for w in (self.lbl_thr, self.sp_thr, self.sl_thr):
            w.setToolTip(tip)

    def _show_summary(self, n: int) -> None:
        """Under the title: the peaks, how they were found, the hand edits."""
        d = self.win.recording.detection
        if d.rpeaks_ok is None:
            self.lbl_summary.setText("Detect the peaks: choose the method and threshold, then "
                                     "Detect peaks.")
            return
        parts = [f"{n:,} peaks", self.cb_method.currentText().split(" (")[0],
                 f"threshold {self.threshold():.2f}"]
        edits = [f"{k} {what}" for k, what in ((len(d.manual_excluded), "excluded"),
                                                (len(d.manual_added), "added")) if k]
        if edits:
            parts.append(", ".join(edits) + " by hand")
        self.lbl_summary.setText(" · ".join(parts))

    def apply_palette(self, p) -> None:
        self._paint_legend(p)
        self.plot.apply_palette(p)
        self._show_peaks() if self.win.recording.detection.rpeaks_ok is not None else None


__all__ = ["DetectionTab", "METHODS", "DEFAULT_METHOD", "MouseECG"]
