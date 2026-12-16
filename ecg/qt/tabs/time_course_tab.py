# -*- coding: utf-8 -*-
"""
ecg.qt.tabs.time_course_tab
---------------------------
Time course: HRV per epoch, in a sliding window, and the time-resolved
autonomic indices (CSI / CPI, optional SPWVD LF / HF).

The three computations are the Tk interface's own AnalysisController
methods (compute_epochs, compute_rolling_hrv, compute_autonomic), run
through the window's FigureHost: they read this tab's entries through the
same names (ent_epoch, _roll_metrics, ent_auto_win...), compute in a
background job (ecg.core.windowed_hrv, ecg.services.autonomic_service) and
draw with the shared figure code. Defaults are those of the Tk tab.
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Optional

from PySide6 import QtCore, QtWidgets

from ecg.core.autonomic import COV_METHODS
from ecg.core.models import MouseECG
from ecg.qt.figure_host import Field, StatusLabel, TextBox
from ecg.qt.theme import current as theme_current
from ecg.app.autonomic_view import normalise_autonomic_params

if TYPE_CHECKING:
    from ecg.qt.main_window import MainWindow

# As the former Tk tab_time_course.py: the metrics offered and those ticked at start-up.
WINDOW_METRICS = (("HR", "HR"), ("SDNN", "SDNN"), ("RMSSD", "RMSSD"), ("pNN6", "pNN6"),
                  ("SD1", "SD1"), ("SD2", "SD2"), ("LF_nu", "LF (n.u.)"),
                  ("HF_nu", "HF (n.u.)"), ("LF_HF", "LF/HF"))
EPOCH_DEFAULTS = ("HR", "SDNN", "RMSSD", "pNN6")
TABLE_PLACEHOLDER = "The values of each window appear here once computed, ready to copy into Excel."
SLIDING_DEFAULTS = ("HR", "SDNN", "RMSSD")


def _spin(value: float, lo: float, hi: float, step: float = 1.0,
          decimals: int = 1) -> QtWidgets.QDoubleSpinBox:
    sp = QtWidgets.QDoubleSpinBox()
    sp.setRange(lo, hi)
    sp.setDecimals(decimals)
    sp.setSingleStep(step)
    sp.setValue(value)
    sp.setMaximumWidth(110)
    return sp


class TimeCourseTab(QtWidgets.QTabWidget):
    def __init__(self, window: "MainWindow") -> None:
        super().__init__(window)
        # The page's title beside its modes (the tab bar, drawn as a
        # segmented control by the style sheet).
        self.setObjectName("TimeCourse")
        spacer = QtWidgets.QWidget()                 # the modes start at the page margin
        spacer.setFixedWidth(20)
        self.setCornerWidget(spacer, QtCore.Qt.Corner.TopLeftCorner)
        self.win = window
        host = window.figures
        ctl = host.analysis_ctrl
        self.addTab(self._epochs_page(host), "Epochs")
        self.addTab(self._sliding_page(host), "Sliding")
        self.addTab(self._autonomic_page(host), "Autonomic")
        self.addTab(self._event_locked_page(host), "Event-locked")
        self._buttons = (self.btn_epochs, self.btn_sliding, self.btn_auto)
        # The mode shown (ui.time_course_mode, saved with sessions); the
        # Event-locked page is part of Tk's Autonomic mode.
        self.currentChanged.connect(lambda i: setattr(
            host.ui, "time_course_mode", ("Epochs", "Sliding", "Autonomic", "Autonomic")[i]))
        self.btn_epochs.clicked.connect(ctl.compute_epochs)
        self.btn_sliding.clicked.connect(ctl.compute_rolling_hrv)
        # An empty figure offers the command that fills it (as its sentence says).
        for slot, btn in (("epochs", self.btn_epochs), ("rolling_hrv", self.btn_sliding),
                          ("autonomic", self.btn_auto), ("event_locked", self.btn_evt)):
            host.slot(slot).set_placeholder_action(btn.text(), btn.click, btn)
        self.btn_auto.clicked.connect(lambda: ctl.compute_autonomic())
        # The out-of-date banner of the page shown (TimeCourseMixin
        # _refresh_time_banner), above the pages, with its Recompute.
        from ecg.qt.widgets.stale_banner import StaleBanner
        corner = QtWidgets.QWidget()
        corner_lay = QtWidgets.QHBoxLayout(corner)
        corner_lay.setContentsMargins(0, 0, 0, 0)
        self.banner = StaleBanner(corner, on_recompute=self.recompute_mode)
        self.banner.setMaximumWidth(900)
        corner_lay.addWidget(self.banner, 1)
        # One rule for the tab (Tom ECG Analysis 6.3, P2-3): what takes under
        # a second is computed when shown; Event-locked keeps its button.
        self.chk_auto = QtWidgets.QCheckBox("Compute automatically")
        self.chk_auto.setChecked(True)
        self.chk_auto.setToolTip(
            "Epochs, Sliding (without LF / HF) and Autonomic take under a second: "
            "computed when shown if missing or out of date, and the epochs after "
            "an analysis. Off: only their Compute buttons. Event-locked always "
            "waits for its button.")
        self.chk_auto.toggled.connect(lambda on: on and self.auto_compute_mode())
        corner_lay.addWidget(self.chk_auto)
        self.setCornerWidget(corner, QtCore.Qt.Corner.TopRightCorner)
        host.sw_epoch = Field(self.chk_auto)
        # The state of what each Compute button computes, with the tab bar's
        # signs (● up to date, ◆ out of date, ○ not computed, ◐ computing).
        self._state_labels = {}
        for module, btn in (("epochs", self.btn_epochs), ("rolling", self.btn_sliding),
                            ("autonomic", self.btn_auto), ("event_locked", self.btn_evt)):
            lbl = QtWidgets.QLabel("")
            self._state_labels[module] = lbl
            self._place_state_label(btn, lbl)
        self.currentChanged.connect(lambda _i: self.refresh_banner())
        self.currentChanged.connect(lambda _i: QtCore.QTimer.singleShot(0, self.auto_compute_mode))
        self.results_changed()

    # ── out of date ─────────────────────────────────────────
    PAGE_MODULES = (("epochs",), ("rolling",), ("autonomic", "event_locked"), ("event_locked",))

    @staticmethod
    def _place_state_label(btn: QtWidgets.QPushButton, lbl: QtWidgets.QLabel) -> None:
        """*lbl* right after *btn* in the row that holds it."""
        def find(layout: "QtWidgets.QLayout") -> bool:
            for i in range(layout.count()):
                item = layout.itemAt(i)
                if item.widget() is btn and isinstance(layout, QtWidgets.QBoxLayout):
                    layout.insertWidget(i + 1, lbl)
                    return True
                if item.layout() is not None and find(item.layout()):
                    return True
            return False
        parent = btn.parentWidget()
        while parent is not None:
            if parent.layout() is not None and find(parent.layout()):
                return
            parent = parent.parentWidget()

    def refresh_states(self) -> None:
        """The sign beside each Compute button (the shell's tick)."""
        from ecg.qt import theme
        from ecg.app.freshness import COMPUTING, OUT_OF_DATE, UP_TO_DATE
        p = theme.current()
        glyphs = {UP_TO_DATE: ("●", p.GREEN, "up to date"),
                  OUT_OF_DATE: ("◆", p.ORANGE, "out of date"),
                  COMPUTING: ("◐", p.BLUE, "computing")}
        fresh = self.win.figures.freshness
        for module, lbl in self._state_labels.items():
            state = fresh.status(module).state
            glyph, color, word = glyphs.get(state, ("○", p.MUTED, "not computed"))
            text = f'<span style="color:{color}">{glyph}</span> {word}'
            if lbl.text() != text:
                lbl.setText(text)

    # Computed when shown (Compute automatically); a Welch PSD per window
    # makes Sliding slow, so it waits for its button when one is ticked.
    AUTO_MODULES = {0: "epochs", 1: "rolling", 2: "autonomic"}
    SLOW_SLIDING = frozenset({"LF_nu", "HF_nu", "LF_HF"})

    def auto_compute_mode(self) -> "Optional[str]":
        """The page shown, computed if it is cheap (under a second on 30
        min: epochs 0.5 s, autonomic 0.2 s, sliding without LF / HF) and
        missing or out of date. Not while Analyze all or another job runs,
        nor before the core analysis, nor when the tab is not shown. Returns
        the module started, or None (TabTimeCourseMixin._auto_compute_time_mode)."""
        from ecg.app.freshness import NOT_COMPUTED, UP_TO_DATE
        win = self.win
        if not self.chk_auto.isChecked() or not self.isVisible():
            return None
        if win.analyze_all_running() or getattr(win, "_active", None):
            return None
        rp = win.recording.detection.rpeaks_ok
        if rp is None or len(rp) < 5:
            return None
        module = self.AUTO_MODULES.get(self.currentIndex())
        if module is None:
            return None
        host = win.figures
        if module == "rolling":
            ticked = {m for m, cb in getattr(host, "_roll_metrics", {}).items() if cb.get()}
            if ticked & self.SLOW_SLIDING:
                return None
        fresh = host.freshness
        running = getattr(host.ui, "running_modules", None) or ()
        if (fresh.status("core").state == NOT_COMPUTED
                or fresh.status(module).state == UP_TO_DATE or module in running):
            return None
        ctl = host.analysis_ctrl
        {"epochs": ctl.compute_epochs, "rolling": ctl.compute_rolling_hrv,
         "autonomic": ctl.compute_autonomic}[module]()
        return module

    def refresh_banner(self) -> None:
        """What is out of date on the page shown: the first module of it;
        the Compute buttons' states; and the page computed when it is cheap
        (Compute automatically)."""
        self.refresh_states()
        self.auto_compute_mode()
        from ecg.app.freshness import stale_banner_text
        host = self.win.figures
        a = host.analysis
        results = {"epochs": a.epoch_df, "rolling": a.rolling_hrv_df,
                   "autonomic": a.autonomic_result, "event_locked": a.event_locked}
        page = self.currentIndex()
        name = ("Epochs", "Sliding", "Autonomic", "Event-locked")[page]
        text = ""
        for module in self.PAGE_MODULES[page]:
            if module == "event_locked" and results[module] is None:
                continue                      # never computed: nothing to warn about
            text = stale_banner_text("Event-locked" if module == "event_locked" else name,
                                     host.freshness.status(module),
                                     host.ui.module_computed_at.get(module),
                                     host.ui.peaks_edited_at,
                                     has_values=results[module] is not None)
            if text:
                break
        self.banner.set_text(text)

    def recompute_mode(self) -> None:
        """TimeCourseMixin._recompute_time_mode, on the page shown."""
        from ecg.app.freshness import UP_TO_DATE
        host = self.win.figures
        ctl, ev = host.analysis_ctrl, host.event_ctrl
        page = self.currentIndex()
        if page == 0:
            ctl.compute_epochs()
        elif page == 1:
            ctl.compute_rolling_hrv()
        elif host.freshness.status("autonomic").state == UP_TO_DATE:
            ev.compute()
        elif host.analysis.event_locked is not None:
            ctl.compute_autonomic(then=ev.compute)
        else:
            ctl.compute_autonomic()

    # ── settings behind a button (as the mockup) ────────────
    def _sheetify(self, lay: QtWidgets.QVBoxLayout, rows: list,
                  keep: "list[QtWidgets.QWidget]") -> None:
        """Move the parameter rows *rows* of a page into a sheet under a
        'Settings…' button; the widgets in *keep* (the Compute button, the
        status lines) stay on the page's top row, after a one-line summary
        of the settings."""
        head = QtWidgets.QHBoxLayout()
        head.setSpacing(10)
        summary = QtWidgets.QLabel("")
        summary.setProperty("muted", True)
        summary.setWordWrap(True)
        head.addWidget(summary, 1)
        sheet = QtWidgets.QWidget()
        sl = QtWidgets.QVBoxLayout(sheet)
        sl.setContentsMargins(14, 10, 14, 10)
        fields: "list[QtWidgets.QWidget]" = []
        for row in rows:
            line = QtWidgets.QHBoxLayout()
            while row.count():
                item = row.takeAt(0)
                w = item.widget()
                if w is None:
                    continue
                if w in keep:
                    continue
                line.addWidget(w)
                fields.append(w)
            line.addStretch(1)
            sl.addLayout(line)
            lay.removeItem(row)
        btn = QtWidgets.QToolButton()
        btn.setText("Settings…")
        btn.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QtWidgets.QMenu(btn)
        wa = QtWidgets.QWidgetAction(menu)
        wa.setDefaultWidget(sheet)
        menu.addAction(wa)
        btn.setMenu(menu)
        head.addWidget(btn)
        for w in keep:
            head.addWidget(w)
        lay.insertLayout(0, head)

        def describe() -> None:
            parts, ticked, label = [], [], None
            for w in fields:
                if isinstance(w, QtWidgets.QCheckBox):
                    if w.isChecked():
                        ticked.append(w.text())
                elif isinstance(w, QtWidgets.QLabel):
                    label = w.text().rstrip(":").strip()
                elif isinstance(w, (QtWidgets.QAbstractSpinBox, QtWidgets.QComboBox)):
                    value = (w.currentText() if isinstance(w, QtWidgets.QComboBox)
                             else w.text().strip())
                    if label and value:
                        parts.append(f"{label} {value}")
                    label = None
            if ticked:
                parts.append(", ".join(ticked))
            summary.setText(" · ".join(parts))
        for w in fields:
            for sig in ("valueChanged", "toggled", "currentTextChanged"):
                if hasattr(w, sig):
                    getattr(w, sig).connect(lambda *_a: describe())
        describe()

    # ── pages ───────────────────────────────────────────────
    def _metrics_row(self, row: QtWidgets.QHBoxLayout, defaults) -> dict:
        row.addWidget(QtWidgets.QLabel("Metrics:"))
        out = {}
        for metric, label in WINDOW_METRICS:
            cb = QtWidgets.QCheckBox(label)
            cb.setChecked(metric in defaults)
            row.addWidget(cb)
            out[metric] = Field(cb)
        return out

    def _results(self, lay: QtWidgets.QVBoxLayout, host, slot: str) -> TextBox:
        canvas = host.slot(slot, self, 12.0, 4.6)
        canvas.setMinimumHeight(420)
        lay.addWidget(canvas, 3)
        legend = QtWidgets.QLabel(host.analysis_ctrl.WINDOWED_LEGEND)
        legend.setProperty("muted", True)
        legend.setWordWrap(True)
        lrow = QtWidgets.QHBoxLayout()
        lrow.addWidget(legend, 1)
        copy = QtWidgets.QPushButton("Copy for Excel")
        copy.setToolTip("The table as tab-separated values: paste it into Excel")
        lrow.addWidget(copy)
        lay.addLayout(lrow)
        box = TextBox()
        copy.clicked.connect(lambda: QtWidgets.QApplication.clipboard().setText(
            box.tsv or box.toPlainText()))
        box.setPlaceholderText(TABLE_PLACEHOLDER)
        lay.addWidget(box, 2)
        from ecg.qt.figure_host import data_table
        lay.addWidget(data_table(box), 2)
        return box

    def _epochs_page(self, host) -> QtWidgets.QWidget:
        page = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(page)
        lay.setContentsMargins(24, 10, 24, 16)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(QtWidgets.QLabel("Window (s):"))
        self.sp_epoch = _spin(MouseECG.EPOCH_DEFAULT_S, MouseECG.EPOCH_MIN_S, 36000.0, 5.0, 0)
        row.addWidget(self.sp_epoch)
        row.addWidget(QtWidgets.QLabel("Overlap (s):"))
        self.sp_overlap = _spin(0.0, 0.0, 36000.0, 5.0, 0)
        row.addWidget(self.sp_overlap)
        self.btn_epochs = QtWidgets.QPushButton("Compute epochs")
        self.btn_epochs.setProperty("action", True)
        row.addWidget(self.btn_epochs)
        host.lbl_epoch_info = StatusLabel("")
        host.lbl_epoch_info.setProperty("muted", True)
        row.addWidget(host.lbl_epoch_info, 1)
        host.lbl_epoch_count = StatusLabel("")
        row.addWidget(host.lbl_epoch_count)
        lay.addLayout(row)
        mrow = QtWidgets.QHBoxLayout()
        host._epoch_metrics = self._metrics_row(mrow, EPOCH_DEFAULTS)
        mrow.addStretch(1)
        lay.addLayout(mrow)
        host.ent_epoch = Field(self.sp_epoch)
        host.ent_overlap = Field(self.sp_overlap)
        host.txt_epochs = self._results(lay, host, "epochs")
        return page

    def _sliding_page(self, host) -> QtWidgets.QWidget:
        page = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(page)
        lay.setContentsMargins(24, 10, 24, 16)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(QtWidgets.QLabel("Window (s):"))
        self.sp_roll_win = _spin(30.0, 3.0, 36000.0, 5.0, 0)
        row.addWidget(self.sp_roll_win)
        row.addWidget(QtWidgets.QLabel("Step (s):"))
        self.sp_roll_step = _spin(5.0, 1.0, 36000.0, 1.0, 0)
        row.addWidget(self.sp_roll_step)
        self.btn_sliding = QtWidgets.QPushButton("Compute sliding window")
        self.btn_sliding.setProperty("action", True)
        row.addWidget(self.btn_sliding)
        host.lbl_roll_status = StatusLabel("")
        host.lbl_roll_status.setProperty("muted", True)
        row.addWidget(host.lbl_roll_status, 1)
        lay.addLayout(row)
        mrow = QtWidgets.QHBoxLayout()
        host._roll_metrics = self._metrics_row(mrow, SLIDING_DEFAULTS)
        mrow.addStretch(1)
        lay.addLayout(mrow)
        # Article-style Poincaré (LW) per Sliding window, as the Tk Autonomic
        # mode's row: in _roll_metrics, on the Sliding window and step.
        lw = QtWidgets.QHBoxLayout()
        lw.addWidget(QtWidgets.QLabel("Article-style Poincaré (LW), per window:"))
        for metric, label in (("CCD", "CCD"), ("SD1_LW", "SD1 (LW)"), ("SD2_LW", "SD2 (LW)")):
            cb = QtWidgets.QCheckBox(label)
            cb.setToolTip("LW: Ledoit-Wolf shrinkage covariance (sklearn), not the article's "
                          "estimator")
            lw.addWidget(cb)
            host._roll_metrics[metric] = Field(cb)
        lw.addStretch(1)
        lay.addLayout(lw)
        host.ent_roll_win = Field(self.sp_roll_win)
        host.ent_roll_step = Field(self.sp_roll_step)
        host.txt_rolling = self._results(lay, host, "rolling_hrv")
        return page

    def _autonomic_page(self, host) -> QtWidgets.QWidget:
        p = normalise_autonomic_params(host.analysis.autonomic_params or None)
        page = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(page)
        lay.setContentsMargins(24, 10, 24, 16)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(QtWidgets.QLabel("Window (s):"))
        self.sp_auto_win = _spin(float(p["window_s"]), 0.5, 600.0, 0.5, 1)
        row.addWidget(self.sp_auto_win)
        row.addWidget(QtWidgets.QLabel("Min RR pairs:"))
        self.sp_auto_pairs = QtWidgets.QSpinBox()
        self.sp_auto_pairs.setRange(1, 10000)
        self.sp_auto_pairs.setValue(int(p["min_pairs"]))
        row.addWidget(self.sp_auto_pairs)
        row.addWidget(QtWidgets.QLabel("Method:"))
        self.cb_auto_method = QtWidgets.QComboBox()
        self.cb_auto_method.addItems(list(COV_METHODS.values()))
        self.cb_auto_method.setCurrentText(COV_METHODS[p["method"]])
        row.addWidget(self.cb_auto_method)
        self.cb_auto_method.setToolTip("How the SD1 / SD2 of each window are estimated")
        self.cb_auto_method.setSizeAdjustPolicy(
            QtWidgets.QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.cb_auto_method.setMinimumContentsLength(34)
        lbl = QtWidgets.QLabel("ks:")
        lbl.setToolTip("Scale of the cardiac sympathetic index (CSI). The paper's value is "
                       "for rats; calibrate it for mice.")
        row.addWidget(lbl)
        self.sp_ks = _spin(float(p["ks"]), 0.0, 1000.0, 0.5, 2)
        self.sp_ks.setToolTip(lbl.toolTip())
        row.addWidget(self.sp_ks)
        lbl = QtWidgets.QLabel("kp:")
        lbl.setToolTip("Scale of the cardiac parasympathetic index (CPI). The paper's value is "
                       "for rats; calibrate it for mice.")
        row.addWidget(lbl)
        self.sp_kp = _spin(float(p["kp"]), 0.0, 1000.0, 0.5, 2)
        self.sp_kp.setToolTip(lbl.toolTip())
        row.addWidget(self.sp_kp)
        row.addStretch(1)
        lay.addLayout(row)
        row = QtWidgets.QHBoxLayout()
        self.btn_calibrate = QtWidgets.QPushButton("Calibrate ks / kp…")
        self.btn_calibrate.setToolTip("Choose ks / kp on the cohort registry's event-locked rows "
                                      "(the paper's values are rat values, not validated in mice)")
        self.btn_calibrate.clicked.connect(self.open_calibration)
        row.addWidget(self.btn_calibrate)
        self.chk_lfhf = QtWidgets.QCheckBox("LF/HF (SPWVD)")
        self.chk_lfhf.setChecked(bool(p["lf_hf"]))
        self.btn_auto = QtWidgets.QPushButton("Compute")
        self.btn_auto.setProperty("action", True)
        row.insertWidget(0, self.chk_lfhf)
        row.insertWidget(1, self.btn_auto)
        row.addStretch(1)
        lay.addLayout(row)
        host.lbl_auto_status = StatusLabel("")
        host.lbl_auto_status.setProperty("muted", True)
        host.lbl_auto_status.setWordWrap(True)
        lay.addWidget(host.lbl_auto_status)
        # AnalysisController reads them as entries / a combobox / a check box.
        host.ent_auto_win = Field(self.sp_auto_win)
        host.ent_auto_minpairs = Field(self.sp_auto_pairs)
        host.cb_auto_method = Field(self.cb_auto_method)
        host.ent_auto_ks = Field(self.sp_ks)
        host.ent_auto_kp = Field(self.sp_kp)
        host.chk_auto_lfhf = Field(self.chk_lfhf, as_int=True)
        canvas = host.slot("autonomic", self, 12.0, 5.0)
        canvas.add_toolbar()                       # as Tk: zoom, move, save
        canvas.setMinimumHeight(460)
        lay.addWidget(canvas, 3)
        lay.addSpacing(10)
        vrow = QtWidgets.QHBoxLayout()
        head = QtWidgets.QLabel("Recording-level values")
        from ecg.qt.widgets.shell import style_heading
        style_heading(head)
        vrow.addWidget(head)
        vrow.addStretch(1)
        copy = QtWidgets.QPushButton("Copy for Excel")
        copy.setToolTip("The recording-level values as text: paste them into Excel")
        vrow.addWidget(copy)
        lay.addLayout(vrow)
        host.txt_autonomic = TextBox()
        host.txt_autonomic.setPlaceholderText(TABLE_PLACEHOLDER)
        copy.clicked.connect(lambda: QtWidgets.QApplication.clipboard().setText(
            host.txt_autonomic.tsv or host.txt_autonomic.toPlainText()))
        lay.addWidget(host.txt_autonomic, 2)
        return page

    def _event_locked_page(self, host) -> QtWidgets.QWidget:
        """Time course > Event-locked: EventLockedController (the Tk one) on
        the host, reading these inputs under the Tk names."""
        from ecg.app.event_locked_controller import EventLockedController
        from ecg.app.event_locked_view import EVENT_TABLE_COLUMNS, EVENT_TABLE_NOTE, \
            EVENT_TABLE_TITLE
        page = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(page)
        lay.setContentsMargins(24, 10, 24, 16)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(QtWidgets.QLabel("Events:"))
        self.cb_evt_label = QtWidgets.QComboBox()
        self.cb_evt_label.setMinimumWidth(160)
        row.addWidget(self.cb_evt_label)
        row.addWidget(QtWidgets.QLabel("Pre (s):"))
        self.sp_evt_pre = _spin(60.0, 0.5, 36000.0, 5.0, 1)
        row.addWidget(self.sp_evt_pre)
        row.addWidget(QtWidgets.QLabel("Post (s):"))
        self.sp_evt_post = _spin(60.0, 0.5, 36000.0, 5.0, 1)
        row.addWidget(self.sp_evt_post)
        self.btn_evt = QtWidgets.QPushButton("Compute event-locked")
        self.btn_evt.setProperty("action", True)
        row.addWidget(self.btn_evt)
        self.chk_evt_z = QtWidgets.QCheckBox("z-score (display)")
        self.chk_evt_z.setToolTip("Traces as z-scores of each event's pre window (display only)")
        row.addWidget(self.chk_evt_z)
        row.addStretch(1)
        lay.addLayout(row)
        host.lbl_evt_status = StatusLabel("")
        host.lbl_evt_status.setProperty("muted", True)
        host.lbl_evt_status.setWordWrap(True)
        lay.addWidget(host.lbl_evt_status)
        host.cb_evt_label = Field(self.cb_evt_label)
        host.ent_evt_pre = Field(self.sp_evt_pre)
        host.ent_evt_post = Field(self.sp_evt_post)
        host.chk_evt_z = Field(self.chk_evt_z, as_int=True)
        body = QtWidgets.QHBoxLayout()
        canvas = host.slot("event_locked", self, 8.0, 5.0)
        canvas.add_toolbar()                       # as Tk: zoom, move, save
        canvas.setMinimumHeight(460)
        body.addWidget(canvas, 3)
        right = QtWidgets.QVBoxLayout()
        host.lbl_evt_table_head = StatusLabel(EVENT_TABLE_TITLE)
        right.addWidget(host.lbl_evt_table_head)
        self.tbl_evt = QtWidgets.QTableWidget(0, len(EVENT_TABLE_COLUMNS))
        self.tbl_evt.setHorizontalHeaderLabels(list(EVENT_TABLE_COLUMNS))
        self.tbl_evt.verticalHeader().setVisible(False)
        self.tbl_evt.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        right.addWidget(self.tbl_evt, 1)
        note = QtWidgets.QLabel(EVENT_TABLE_NOTE)
        note.setProperty("muted", True)
        note.setWordWrap(True)
        right.addWidget(note)
        bar = QtWidgets.QHBoxLayout()
        self.btn_evt_save = QtWidgets.QPushButton("Save to cohort registry")
        self.btn_evt_save.setToolTip("Store this recording's per-event values in the local "
                                     "registry with the Subject ID and the method / window / "
                                     "ks / kp")
        self.btn_evt_csv = QtWidgets.QPushButton("Export CSV…")
        bar.addWidget(self.btn_evt_save)
        bar.addWidget(self.btn_evt_csv)
        bar.addStretch(1)
        self.btn_to_compare = QtWidgets.QPushButton("Compare segments →")
        self.btn_to_compare.setToolTip("Open the Compare segments tab: time windows chosen by "
                                       "hand, block statistics, tachograms and Poincaré, no "
                                       "annotation needed (Ctrl+M)")
        self.btn_to_compare.clicked.connect(
            lambda: self.win.tabs.setCurrentWidget(self.win.compare))
        bar.addWidget(self.btn_to_compare)
        right.addLayout(bar)
        body.addLayout(right, 2)
        lay.addLayout(body, 1)
        host.txt_event_locked = TextBox()
        host.txt_event_locked.setPlaceholderText(TABLE_PLACEHOLDER)
        lay.addWidget(host.txt_event_locked)
        host._fill_event_rows = self._fill_event_rows
        ctl = EventLockedController(host)
        host.event_ctrl = ctl
        self.btn_evt.clicked.connect(ctl.compute)
        self.chk_evt_z.toggled.connect(lambda *_a: ctl.on_zscore_toggle())
        self.btn_evt_save.clicked.connect(ctl.save_to_registry)
        self.btn_evt_csv.clicked.connect(ctl.export_csv)
        ctl.apply_params(host.analysis.event_locked_params)
        ctl.invalidate(None)
        return page

    def open_calibration(self) -> None:
        """EventLockedController.open_calibration, with the Qt dialog."""
        from ecg.qt.dialogs.calibration_dialog import CalibrationDialog
        ctl = self.win.figures.event_ctrl
        ks, kp = ctl.current_gains()
        _fp, _sub, project = ctl._identity()
        self.calibration = CalibrationDialog(self.win, ks=ks, kp=kp,
                                             config=ctl.current_config(), project=project,
                                             on_apply=ctl.apply_gains)
        self.calibration.show()

    def _fill_event_rows(self, rows) -> None:
        """The compact per-event table (TimeCourseMixin._fill_event_rows)."""
        from PySide6 import QtGui
        t = self.tbl_evt
        t.setRowCount(0)
        warn = QtGui.QColor(theme_current().ORANGE)
        for r, row in enumerate(rows):
            t.insertRow(r)
            for c, text in enumerate((row.onset, row.hr, row.csi, row.cpi, row.valid)):
                item = QtWidgets.QTableWidgetItem(text)
                if c >= 4 and not row.is_valid:
                    item.setForeground(warn)
                t.setItem(r, c, item)
        t.resizeColumnsToContents()

    # ── state ───────────────────────────────────────────────
    def results_changed(self) -> None:
        """Epochs / Sliding need Analyze's results, Autonomic only peaks."""
        rec = self.win.recording
        has_results = rec.analysis.results is not None
        self.btn_epochs.setEnabled(has_results)
        self.btn_sliding.setEnabled(has_results)
        self.btn_auto.setEnabled(rec.detection.rpeaks_ok is not None)
        if not has_results:
            host = self.win.figures
            for name in ("epochs", "rolling_hrv"):
                host.slot(name).clear()
            host.txt_epochs.setPlainText("")
            host.txt_rolling.setPlainText("")
            rec.analysis.epoch_df = rec.analysis.rolling_hrv_df = None
