# -*- coding: utf-8 -*-
"""
ecg.qt.tabs.events_tab
----------------------
Events: abnormal-rhythm classification (bradycardia / tachycardia relative
to the recording's own baseline, pauses, premature beats, irregular runs,
AV-conduction delay when intervals were measured), its overview ribbon,
the list of events and the ECG around the one selected.

Classification is the Tk interface's AnalysisController.
run_arrhythmia_analysis (ecg.services.events_service), run through the
FigureHost; the ribbon and the ECG view are its figure code. Settings and
defaults are those of the Tk tab (baseline 30 s, bradycardia 20 %, 10
beats).
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6 import QtCore, QtGui, QtWidgets

from ecg.core.models import event_kind_label
from ecg.qt import theme
from ecg.qt.figure_host import StatusLabel, Value

if TYPE_CHECKING:
    from ecg.qt.main_window import MainWindow

NEEDS_PEAKS = "Detect the peaks, then classify."
READY = ("Click Classify events to find the bradycardia and tachycardia episodes, pauses "
         "and premature beats.")
COLUMNS = ("#", "Event", "Start", "End", "Beats", "HR", "Δ base", "Severity")
# Short headers (every column in view); their tooltips say the rest.
COLUMN_TIPS = {"Start": "Start of the episode (s)", "End": "End of the episode (s)",
               "HR": "Mean heart rate of the episode (bpm)",
               "Δ base": "Heart rate change against the baseline (%)",
               "Event": "The episode's kind (the whole name in the tooltip of its cell)"}


def set_window(spin: QtWidgets.QDoubleSpinBox, value: float) -> None:
    """*value* in the window spin box without its signal; its maximum
    widens to take it (a wheel zoom or an event can go past 120 s on a long
    recording: clamped, the redraw would read 120 s back)."""
    if value > spin.maximum():
        spin.setMaximum(float(value))
    spin.blockSignals(True)
    spin.setValue(float(value))
    spin.blockSignals(False)


class _WindowEntry:
    """The trace's window (s) as the controllers read and write it (Tk's
    entry: get, delete(0, "end") / insert(0, v)): the spin box, set without
    re-centring the trace (a wheel zoom keeps its own position)."""

    def __init__(self, spin: QtWidgets.QDoubleSpinBox) -> None:
        self._spin = spin

    def get(self) -> float:
        return self._spin.value()

    def delete(self, *_a) -> None:
        pass

    def insert(self, _index, value) -> None:
        set_window(self._spin, float(value))


class EventsTab(QtWidgets.QWidget):
    def __init__(self, window: "MainWindow") -> None:
        super().__init__(window)
        self.win = window
        host = window.figures
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(24, 16, 24, 16)
        lay.setSpacing(12)
        from ecg.qt.widgets.shell import page_header
        lay.addLayout(page_header('Events'))

        # The Tk arrangement: one card with Classify and its settings, what
        # the events rest on and the ribbon; below, the list (left) and the
        # selected event's ECG (right) with its controls underneath.
        bar = QtWidgets.QFrame(objectName="Card")
        bar_lay = QtWidgets.QVBoxLayout(bar)
        bar_lay.setContentsMargins(16, 12, 16, 12)
        row = QtWidgets.QHBoxLayout()
        bar_lay.addLayout(row)
        self.btn_classify = QtWidgets.QPushButton("Classify events")
        self.btn_classify.setProperty("action", True)
        self.btn_classify.setEnabled(False)
        self.btn_classify.clicked.connect(host.analysis_ctrl.run_arrhythmia_analysis)
        row.addWidget(self.btn_classify)
        row.addSpacing(8)

        def spin(label: str, value: float, lo: float, hi: float, tip: str) -> QtWidgets.QDoubleSpinBox:
            row.addWidget(QtWidgets.QLabel(label))
            sp = QtWidgets.QDoubleSpinBox()
            sp.setRange(lo, hi)
            sp.setDecimals(0)
            sp.setValue(value)
            sp.setToolTip(tip)
            row.addWidget(sp)
            return sp

        self.sp_baseline = spin("Baseline: first", 30, 5, 36000,
                                "Window at the start of the analyzed span that sets the "
                                "recording's own baseline heart rate")
        row.addWidget(QtWidgets.QLabel("s of the analysis window"))
        self.sp_brady = spin("ΔHR threshold (%)", 20, 5, 60,
                             "Deviation from the baseline heart rate that counts")
        self.sp_min_beats = spin("Min run (beats)", 10, 3, 10000,
                                 "Shortest bradycardia / tachycardia episode, beats")
        row.addStretch(1)
        self.btn_copy = QtWidgets.QPushButton("Copy for Excel")
        self.btn_copy.setToolTip("The events as tab-separated text: paste them into Excel")
        self.btn_copy.clicked.connect(host.analysis_ctrl.copy_arrhythmia_tsv)
        row.addWidget(self.btn_copy)
        lay.addWidget(bar)
        host.ent_arr_baseline = Value(self.sp_baseline.value)
        host.ent_arr_brady_pct = Value(self.sp_brady.value)
        host.ent_arr_min_beats = Value(lambda: int(self.sp_min_beats.value()))
        # What the events rest on (the baseline's window and value, the
        # AV-delay check): AnalysisController.refresh_events_head, as in Tk.
        host.lbl_arr_baseline = StatusLabel(
            host.analysis_ctrl.events_readout_text(window.recording.analysis.arrhythmia_run))
        host.lbl_arr_baseline.setWordWrap(True)
        bar_lay.addWidget(host.lbl_arr_baseline)
        host.lbl_arrhythmia_status = StatusLabel(NEEDS_PEAKS)
        host.lbl_arrhythmia_status.setProperty("muted", True)
        host.lbl_arrhythmia_status.setWordWrap(True)
        bar_lay.addWidget(host.lbl_arrhythmia_status)
        from ecg.qt.widgets.stale_banner import StaleBanner
        self.banner = StaleBanner(self)
        lay.addWidget(self.banner)

        ribbon = host.slot("arr_ribbon", self, 12.0, 2.0)
        ribbon.set_placeholder_action("Classify events", self.btn_classify.click,
                                      self.btn_classify)
        ribbon.setMinimumHeight(190)
        bar_lay.addWidget(ribbon)

        split = QtWidgets.QSplitter(QtCore.Qt.Orientation.Horizontal)
        self.table = QtWidgets.QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.itemSelectionChanged.connect(self._selected)
        # Every column in view, no side scroll: the numbers at their width,
        # the event's name taking the rest (cut with "…", whole in its tooltip).
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeMode.Stretch)
        header.setStretchLastSection(False)
        self.table.setTextElideMode(QtCore.Qt.TextElideMode.ElideRight)
        self.table.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        for c, name in enumerate(COLUMNS):
            if name in COLUMN_TIPS:
                self.table.horizontalHeaderItem(c).setToolTip(COLUMN_TIPS[name])
        left = QtWidgets.QFrame(objectName="Card")
        ll = QtWidgets.QVBoxLayout(left)
        ll.setContentsMargins(14, 12, 14, 12)
        ll.setSpacing(4)
        # The list's title, the severity key and the premature-beat counts
        # (refresh_events_head / refresh_premature_label), as in Tk.
        host.lbl_arr_events_head = StatusLabel("EVENTS")
        host.lbl_arr_events_head.setProperty("role", "section")
        ll.addWidget(host.lbl_arr_events_head)
        key = QtWidgets.QLabel("ALERT = pause / premature run (≥ 3) · WARNING = brady / tachy / "
                               "AV-delay run, premature couplet · INFO = irregular run, "
                               "isolated premature beat")
        key.setProperty("muted", True)
        key.setWordWrap(True)
        ll.addWidget(key)
        from ecg.qt.widgets.shell import autohide
        host.lbl_arr_premature = autohide(StatusLabel(""))
        host.lbl_arr_premature.setWordWrap(True)
        host.lbl_arr_premature.setProperty("warn", True)      # follows the theme
        ll.addWidget(host.lbl_arr_premature)
        ll.addWidget(self.table, 1)
        split.addWidget(left)
        right = QtWidgets.QFrame(objectName="Card")
        rl = QtWidgets.QVBoxLayout(right)
        rl.setContentsMargins(14, 12, 14, 12)
        # The selected event on its own line, above its controls: on the same
        # line its full text set the width of the pane and squeezed the list.
        host.lbl_arr_event_title = StatusLabel("Select an event")
        host.lbl_arr_event_title.setWordWrap(True)
        rl.addWidget(host.lbl_arr_event_title)
        head = QtWidgets.QHBoxLayout()
        nav = host.nav_ctrl
        for text, tip, fn in (
                ("Previous", "The event before the one selected", lambda: self.step_event(-1)),
                ("Next", "The event after the one selected", lambda: self.step_event(+1))):
            b = QtWidgets.QPushButton(text)
            b.setToolTip(tip)
            b.clicked.connect(fn)
            head.addWidget(b)
        self.btn_edit = QtWidgets.QPushButton("Edit peaks here")
        self.btn_edit.setCheckable(True)
        self.btn_edit.setToolTip("Left click near a peak on the trace below: exclude / restore "
                                 "it. Right click: add a peak at the local maximum (or remove "
                                 "one added by hand). Undo: Ctrl+Z.")
        self.btn_edit.toggled.connect(self._edit_toggled)
        head.addWidget(self.btn_edit)
        head.addStretch(1)
        head.addWidget(QtWidgets.QLabel("Window (s)"))
        self.sp_win = QtWidgets.QDoubleSpinBox()
        self.sp_win.setRange(0.1, 120.0)
        self.sp_win.setValue(3.0)
        self.sp_win.valueChanged.connect(self._window_changed)
        head.addWidget(self.sp_win)
        for text, step in (("◀", -1), ("▶", +1)):
            b = QtWidgets.QPushButton(text)
            b.setToolTip("Pan the trace")
            b.setMaximumWidth(36)
            b.clicked.connect(lambda _c=False, d=step: nav.arr_navigate(d))
            head.addWidget(b)
        host.ent_arr_win = _WindowEntry(self.sp_win)
        detail = host.slot("arr_detail", right, 9.0, 4.0)
        detail.setMinimumHeight(240)          # the page does not scroll: it must fit 900 px
        detail.canvas.mpl_connect("button_press_event", host.analysis_ctrl.on_arr_detail_click)
        # Tk's wheel zoom on this trace: the window 0.8 / 1.25 times as long
        # per notch around the pointer (AnalysisController.on_arr_scroll).
        detail.canvas.wheel_always = True
        detail.canvas.mpl_connect("scroll_event", host.analysis_ctrl.on_arr_scroll)
        detail.setToolTip("Wheel: zoom the time around the pointer")
        rl.addWidget(detail, 1)
        rl.addLayout(head)
        split.addWidget(right)
        split.setSizes([560, 820])
        # The list keeps ~two fifths of the width when the window is laid
        # out: its columns all in view.
        split.setStretchFactor(0, 2)
        split.setStretchFactor(1, 3)
        lay.addWidget(split, 1)
        host.on_events_list = self.show_events
        # What AnalysisController.on_arr_detail_click calls on the app (Tk's
        # DetectionController): the undo snapshot, the peaks rebuilt, the
        # Signal & Detection trace and the Undo buttons follow.
        # (window.detection is set once every tab is built: looked up at call time.)
        def _push_undo() -> None:
            from ecg.core.peak_editing import push_undo
            d = window.recording.detection
            window.detection.mark_peaks_edited()
            push_undo(d.edit_undo, d.edit_redo, d.manual_excluded, d.manual_added)
            window.detection._update_undo_buttons()
        host._push_edit_undo = _push_undo
        host._run_detection = lambda _thr=None: window.detection.apply_threshold()
        host._update_undo_btns = lambda: window.detection._update_undo_buttons()
        host._draw_detail = lambda *_a: None        # apply_threshold redraws it
        host.btn_arr_edit = Value(lambda: None)
        host.lbl_arr_edit_hint = Value(lambda: None)

    def _edit_toggled(self, on: bool) -> None:
        """AnalysisController.toggle_arr_edit_mode, the button holding the state."""
        a = self.win.recording.analysis
        a.arr_edit_mode = bool(on)
        self.btn_edit.setText("Edit mode on" if on else "Edit peaks here")
        if a.arr_selected_idx >= 0:
            self.win.figures._draw_arr_detail()

    def step_event(self, direction: int) -> None:
        """NavigationController.arr_step_event, the table row selected with it."""
        a = self.win.recording.analysis
        n = len(a.arrhythmia_events)
        if not n:
            return
        cur = a.arr_selected_idx
        idx = (0 if direction > 0 else n - 1) if cur < 0 else cur + direction
        if 0 <= idx < n:
            self.table.selectRow(idx)          # -> _selected -> select_arrhythmia_event

    def refresh_banner(self) -> None:
        """TabEventsMixin._refresh_events_readout: the events shown no longer
        match the peaks."""
        from ecg.app.freshness import stale_banner_text
        host = self.win.figures
        self.banner.set_text(stale_banner_text("Events", host.freshness.status("events"), None,
                                               host.ui.peaks_edited_at))

    def peaks_changed(self) -> None:
        has = self.win.recording.detection.rpeaks_ok is not None
        self.btn_classify.setEnabled(has)
        lbl = self.win.figures.lbl_arrhythmia_status
        if lbl.text() in (NEEDS_PEAKS, READY):     # the prompt, not a classification's summary
            lbl.configure(text=READY if has else NEEDS_PEAKS)

    def show_events(self, events: list) -> None:
        """The event list (AnalysisController.build_event_cards, as a table)."""
        self.table.setRowCount(len(events))
        p = theme.current()
        sev_colors = {"alert": p.RED, "warning": p.ORANGE, "info": p.BLUE}
        for i, ev in enumerate(events):
            delta = f"{ev.delta_pct:+.0f} %" if ev.baseline_hr else ""
            values = (str(i + 1), event_kind_label(ev.kind), f"{ev.t_start:.2f}",
                      f"{ev.t_end:.2f}", str(ev.n_beats), f"{ev.hr_mean:.0f}", delta,
                      ev.severity)
            for c, text in enumerate(values):
                item = QtWidgets.QTableWidgetItem(text)
                if c in (0, 2, 3, 4, 5, 6):
                    item.setTextAlignment(QtCore.Qt.AlignmentFlag.AlignRight
                                          | QtCore.Qt.AlignmentFlag.AlignVCenter)
                if c == 1:
                    item.setToolTip(text)
                if c == 7 and text in sev_colors:      # the severity in its colour
                    item.setForeground(QtGui.QBrush(QtGui.QColor(sev_colors[text])))
                self.table.setItem(i, c, item)

    def _selected(self) -> None:
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            return
        self.win.figures._select_arrhythmia_event(rows[0].row())
        a = self.win.recording.analysis
        set_window(self.sp_win, a.arr_win)     # the event may have widened it

    def _window_changed(self, value: float) -> None:
        a = self.win.recording.analysis
        if a.arr_selected_idx >= 0:
            a.arr_win = float(value)
            self.win.figures._draw_arr_detail()

    def clear(self) -> None:
        self.table.setRowCount(0)
        for name in ("arr_ribbon", "arr_detail"):
            self.win.figures.slot(name).clear()
        self.win.figures.lbl_arr_event_title.configure(text="Select an event")
        self.win.figures.lbl_arrhythmia_status.configure(text=NEEDS_PEAKS)
        self.btn_edit.setChecked(False)           # a new file: edit mode off
