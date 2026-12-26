# -*- coding: utf-8 -*-
"""
ecg.qt.tabs.compare_tab
-----------------------
Compare segments: 1 to MAX_SEGMENTS windows of the recording typed in, the
statistics of each (ecg.core.analysis.compute_segment_stats in a background
job, with the HRV RR bounds, the artifact breaks and the frequency bands of
the analysis), the descriptive block-mean comparison with a chosen
reference (compare_segments, quality_flags), the metric table, the RR
tachograms or Poincaré plots, and the Excel / CSV export and the table on
the clipboard (ecg.io.segment_export).

The computation is that of the Tk tab (compare_segments.py
_run_compare / _on_done), and its result is kept the same way
(analysis.last_comparison) for the Report exports.

The configurations, the Prism / figure exports, Add to group table, the
group Poincaré and the setup kept in sessions: ecg.qt.tabs.compare_more.
"""
from __future__ import annotations

import logging
from html import escape
from typing import TYPE_CHECKING, Any, Optional

import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets

from ecg.core.analysis import (compare_segments, compute_segment_stats, lf_min_duration_s,
                               rmssd_limit_text, segment_comparison_text, short_window_text)
from ecg.core.metric_families import by_family, family_of
from ecg.core.models import MouseECG
from ecg.core.segment_plan import (MAX_SEGMENTS, PAIRS, PAIRWISE, comparators_caption,
                                   comparators_reference, comparison_pairs, quality_flags,
                                   reference_comparators, unique_tags)
from ecg.io.segment_export import ComparisonResult, comparison_tsv, write_csv, write_xlsx
from ecg.qt import theme
from ecg.qt.figure_host import StatusLabel
from ecg.qt.tabs.compare_more import CompareMoreMixin, fmt_s

if TYPE_CHECKING:
    from ecg.qt.main_window import MainWindow

log = logging.getLogger("ecg")

# The former Tk tab's CompareSegmentsMixin._SEGMENT_TABLE_METRICS
METRICS: "list[tuple[str, str, str]]" = [
    ("n_beats", "Beats", ""), ("duration_s", "Duration", "s"),
    ("n_blocks", "Blocks used (n)", ""), ("hr_block_mean", "HR, mean of block means", "bpm"),
    ("hr_block_sd", "HR, SD of block means", "bpm"), ("hr_mean", "Mean HR (60000/mean NN)", "bpm"),
    ("hr_sd", "Instantaneous HR SD", "bpm"), ("hr_min", "Min inst. HR (2nd %ile)", "bpm"),
    ("hr_max", "Max inst. HR (98th %ile)", "bpm"), ("rr_mean", "Mean RR", "ms"),
    ("rr_sd", "RR SD", "ms"), ("rr_cv", "RR CV", "%"), ("sdnn", "SDNN", "ms"),
    ("rmssd", "RMSSD", "ms"), ("pnn6", "pNN6", "%"), ("lf", "LF power", "ms²"),
    ("hf", "HF power", "ms²"), ("lf_nu", "LF (n.u.)", "%"), ("hf_nu", "HF (n.u.)", "%"),
    ("lf_hf", "LF/HF", ""), ("sd1", "Poincaré SD1", "ms"), ("sd2", "Poincaré SD2", "ms"),
    ("sd_ratio", "SD1/SD2", "")]
_COUNT_KEYS = {"n_beats", "n_blocks", "duration_s"}


def fmt_value(key: str, v: Any) -> str:
    """The table's number format (_fmt / _fmt_cell of the Tk tab)."""
    try:
        fv = float(v)
    except (TypeError, ValueError):
        return str(v) if v else "—"
    if not np.isfinite(fv):
        return "—"
    if key in _COUNT_KEYS and fv.is_integer():
        return f"{fv:.0f}"
    if abs(fv) >= 100:
        return f"{fv:.1f}"
    if abs(fv) >= 10:
        return f"{fv:.2f}"
    return f"{fv:.3f}"


def fmt_delta(va: float, vb: float) -> str:
    d = (100.0 * (vb - va) / abs(va)
         if np.isfinite(va) and np.isfinite(vb) and abs(va) > 1e-9 else float("nan"))
    if not np.isfinite(d):
        return "—"
    if abs(d) < 0.05:
        return "0.0 %"
    return f"{'▲' if d > 0 else '▼'} {abs(d):.1f} %"


def segment_names(segs: "list[dict]") -> "list[str]":
    """_seg_names: the labels, or the unique tags when two clash."""
    labels = [str(s.get("label") or "").strip() for s in segs]
    tags = unique_tags(labels)
    if tags == labels:
        return labels
    return [f"{t}: {lbl}" if lbl else t for t, lbl in zip(tags, labels)]


def run_segments(sig: np.ndarray, rp: np.ndarray, fs: float,
                 windows: "list[tuple[str, float, float]]", **seg_kw: Any) -> "list[dict]":
    """The background part of _run_compare."""
    return [compute_segment_stats(sig, rp, fs, lo, hi, lbl, **seg_kw) for lbl, lo, hi in windows]


# Shown once the recording's intervals are measured (Morphology & Intervals,
# or by the Compare run itself): median of the rows whose R peak is in the
# segment. Amplitudes from the PR baseline, in the recording's units; the T
# one only while QT is reported.
SEGMENT_INTERVAL_METRICS: "list[tuple[str, str, str]]" = [
    ("pr_median",  "PR (median)",               "ms"),
    ("qrs_median", "QRS (median)",              "ms"),
    ("p_amp",      "P amplitude (median)",      "signal units"),
    ("r_amp",      "R amplitude (median)",      "signal units"),
    ("s_amp",      "S amplitude (median)",      "signal units"),
    ("j_amp",      "J wave amplitude (median)", "signal units"),
    ("t_amp",      "T amplitude (median)",      "signal units"),
]


def segment_interval_metrics(segs: "Optional[list[dict]]" = None
                             ) -> "list[tuple[str, str, str]]":
    """The interval rows of a comparison table (T only while QT is
    reported), those the segments carry a value for (all without *segs*)."""
    from ecg.core import models as _models
    rows = [m for m in SEGMENT_INTERVAL_METRICS if m[0] != "t_amp" or _models.QT_REPORTED]
    if segs is None:
        return rows
    return [m for m in rows if any(np.isfinite(s_.get(m[0], np.nan)) for s_ in segs)]


STATS_NOTE = ("Δ HR: change of the mean heart rate (60000 / mean NN) against the "
              "reference. Under it: the mean HR of both segments, then the means of "
              "their non-overlapping blocks (± SD, number of blocks) and a descriptive "
              "Mann-Whitney p on those block means.")


class CompareTab(CompareMoreMixin, QtWidgets.QScrollArea):
    def __init__(self, window: "MainWindow") -> None:
        super().__init__(window)
        self.win = window
        host = window.figures
        self.setWidgetResizable(True)
        page = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(page)
        self.setWidget(page)
        lay.setContentsMargins(24, 16, 24, 16)
        lay.setSpacing(12)
        from ecg.qt.widgets.shell import autohide, page_header
        lay.addLayout(page_header('Compare segments'))
        self.segs: "list[dict]" = []
        # The colour of each segment shown (segment_color_slots of its row's
        # choice when it was compared; moved and changed with the rows).
        self.seg_colors: "list[str]" = []
        self.ref: Any = 0
        self.jitter = True

        card = QtWidgets.QFrame(objectName="Card")
        cl = QtWidgets.QVBoxLayout(card)
        cl.addWidget(QtWidgets.QLabel("<b>Segments</b> (label, start and end in seconds)"))
        self._build_config_bar(cl)
        self.rows = QtWidgets.QTableWidget(0, 4)
        self.rows.setHorizontalHeaderLabels(["Label", "Start (s)", "End (s)", ""])
        # Column 3: each row's colour (■, a click picks it) and ▲ / ▼, which
        # move the segment: the table, plots and exports follow its order.
        self._inflight = False
        self.rows.verticalHeader().setVisible(False)
        hh = self.rows.horizontalHeader()
        hh.setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeMode.Stretch)
        for c in (1, 2):
            hh.setSectionResizeMode(c, QtWidgets.QHeaderView.ResizeMode.Fixed)
            self.rows.setColumnWidth(c, 140)
        hh.setSectionResizeMode(3, QtWidgets.QHeaderView.ResizeMode.Fixed)
        self.rows.setColumnWidth(3, 96)
        # As tall as its rows (fit_rows): a fixed 220 px box left a blank
        # band under the usual two segments.
        model = self.rows.model()
        for sig in (model.rowsInserted, model.rowsRemoved, model.modelReset):
            sig.connect(self._fit_rows)          # a method: dropped with the page
        cl.addWidget(self.rows)
        bar = QtWidgets.QHBoxLayout()
        self.btn_add = QtWidgets.QPushButton("Add segment")
        self.btn_add.clicked.connect(self.add_segment)
        self.btn_remove = QtWidgets.QPushButton("Remove selected")
        self.btn_remove.clicked.connect(self.remove_segments)
        bar.addWidget(self.btn_add)
        bar.addWidget(self.btn_remove)
        bar.addSpacing(16)
        bar.addWidget(QtWidgets.QLabel("Block (s):"))
        self.sp_block = QtWidgets.QDoubleSpinBox()
        self.sp_block.setRange(0.1, 36000)
        self.sp_block.setDecimals(1)
        self.sp_block.setValue(float(MouseECG.SEGMENT_BLOCK_S))
        self.sp_block.setToolTip("Each segment is summarised by its non-overlapping blocks of "
                                 "this length (no beat-level test: beats are not replicates)")
        bar.addWidget(self.sp_block)
        self.btn_run = QtWidgets.QPushButton("Compare")
        self.btn_run.setProperty("action", True)
        self.btn_run.setEnabled(False)
        self.btn_run.clicked.connect(self.run)
        bar.addWidget(self.btn_run)
        self.lbl_status = StatusLabel("Detect the peaks first.")
        self.lbl_status.setProperty("muted", True)
        self.lbl_status.setWordWrap(True)
        bar.addWidget(self.lbl_status, 1)
        cl.addLayout(bar)
        lay.addWidget(card)

        res = QtWidgets.QFrame(objectName="Card")
        rl = QtWidgets.QVBoxLayout(res)
        # One header row: the title, what the statistics mean (behind the
        # "?"), then the reference of the Δ % and the figure's view.
        from ecg.qt.widgets.shell import help_badge, style_heading
        ref_row = QtWidgets.QHBoxLayout()
        title = QtWidgets.QLabel("Results")
        style_heading(title)
        ref_row.addWidget(title)
        self.help_stats = help_badge(STATS_NOTE)
        ref_row.addWidget(self.help_stats)
        ref_row.addStretch(1)
        ref_row.addWidget(QtWidgets.QLabel("Δ % against"))
        self.cb_ref = QtWidgets.QComboBox()
        self.cb_ref.setMinimumWidth(200)
        self.cb_ref.activated.connect(self._ref_picked)
        ref_row.addWidget(self.cb_ref)
        ref_row.addSpacing(12)
        self.cb_view = QtWidgets.QComboBox()
        for text, key in (("RR tachograms", "rr"), ("HR tachograms", "hr"),
                          ("Breathing", "br"), ("Poincaré", "poincare")):
            self.cb_view.addItem(text, key)
        self.cb_view.currentIndexChanged.connect(lambda *_a: self.redraw_plot())
        ref_row.addWidget(self.cb_view)
        self.chk_jitter = QtWidgets.QCheckBox("Jitter")
        self.chk_jitter.setChecked(True)
        self.chk_jitter.setToolTip("Poincaré: spread the points that RR quantisation stacks")
        self.chk_jitter.toggled.connect(lambda on: (setattr(self, "jitter", on),
                                                    self.redraw_plot()))
        ref_row.addWidget(self.chk_jitter)
        rl.addLayout(ref_row)
        # The main measure, above the table: the change of heart rate of each
        # comparison, its block statistics in one quiet line under it; then
        # the segments' quality in one line (each problem named).
        self.lbl_dhr = QtWidgets.QLabel("")
        self.lbl_dhr.setWordWrap(True)
        self.lbl_dhr.setTextFormat(QtCore.Qt.TextFormat.RichText)
        rl.addWidget(autohide(self.lbl_dhr))
        self.lbl_flags = QtWidgets.QLabel("")
        self.lbl_flags.setWordWrap(True)
        self.lbl_flags.setTextFormat(QtCore.Qt.TextFormat.RichText)
        rl.addWidget(autohide(self.lbl_flags))
        self.table = QtWidgets.QTableWidget(0, 0)
        # Each segment's column named in its colour (the stylesheet's grey
        # header won over it).
        from ecg.qt.figure_host import ColorHeader
        self.table.setHorizontalHeader(ColorHeader(QtCore.Qt.Orientation.Horizontal, self.table))
        self.table.verticalHeader().setVisible(False)
        from ecg.qt.figure_host import compact_rows
        compact_rows(self.table)
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        # The table and the figure side by side, sharing the height of the
        # card (they were stacked: two 420 px blocks, mostly empty).
        self.table.setMinimumHeight(360)
        self.plot = host.slot("compare", page, 8.0, 4.4)
        self.plot.set_placeholder_action("Compare", self.btn_run.click, self.btn_run)
        # Tk: Y min / max and the wheel zoom on this figure; here its toolbar
        # (zoom to a box, move, back to the whole view, save) and Ctrl + wheel.
        self.plot.add_toolbar()
        self.plot.enable_wheel_yzoom()
        self.plot.setMinimumHeight(360)
        body = QtWidgets.QHBoxLayout()
        body.setSpacing(12)
        body.addWidget(self.table, 2)
        body.addWidget(self.plot, 3)
        rl.addLayout(body, 1)
        # The descriptive block statistics, short, under the table and plot
        # (the block means themselves are rows of the table).
        self.lbl_blocks = QtWidgets.QLabel("")
        self.lbl_blocks.setWordWrap(True)
        self.lbl_blocks.setProperty("muted", True)
        rl.addWidget(autohide(self.lbl_blocks))
        ex = QtWidgets.QHBoxLayout()
        exp_head = QtWidgets.QLabel("EXPORT")
        style_heading(exp_head)
        ex.addWidget(exp_head)
        self.btn_excel = QtWidgets.QPushButton("Excel…")
        self.btn_excel.setProperty("action", True)
        self.btn_excel.setToolTip("Excel workbook (or CSV): the comparison, the Δ % sheet of the "
                                  "main measures, the segments and their quality")
        self.btn_excel.clicked.connect(self.export_excel)
        self.btn_copy = QtWidgets.QPushButton("Copy table")
        self.btn_copy.clicked.connect(self.copy_table)
        self.export_buttons = [self.btn_excel, self.btn_copy]
        self.export_buttons += self._build_more_exports(ex)
        for b in self.export_buttons:
            b.setEnabled(False)
        self.lbl_exp = QtWidgets.QLabel("")
        self.lbl_exp.setWordWrap(True)
        ex.addWidget(self.lbl_exp, 1)
        rl.addLayout(ex)
        lay.addWidget(res, 1)
        self._build_group_card(lay)
        self._fit_rows()

    # ── segments ────────────────────────────────────────────
    def _fit_rows(self, *_args) -> None:
        """The segment table as tall as its rows (at least two)."""
        t = self.rows
        row_h = t.verticalHeader().defaultSectionSize()
        n = max(t.rowCount(), 2)
        t.setFixedHeight(t.horizontalHeader().sizeHint().height()
                         + n * row_h + 2 * t.frameWidth() + 2)

    def _duration(self) -> float:
        s = self.win.recording.signal
        return float(len(s.filtered)) / s.fs if s.filtered is not None and s.fs else 0.0

    def set_rows(self, values: "list[tuple]") -> None:
        """The rows (label, start, end[, colour as chosen])."""
        self.rows.setRowCount(0)
        for v in values:
            self._append_row(*v)
        self.btn_add.setEnabled(self.rows.rowCount() < MAX_SEGMENTS)

    def _append_row(self, lbl: str, lo: "Any", hi: "Any", color: "Optional[str]" = None) -> None:
        """A row; None leaves a time empty, to type (a text is kept as typed)."""
        from ecg.app.compare_helpers import normalize_segment_color

        def _t(v: Any) -> str:
            return "" if v is None else (fmt_s(v) if isinstance(v, (int, float)) else str(v))
        r = self.rows.rowCount()
        self.rows.insertRow(r)
        for c, v in enumerate((lbl, _t(lo), _t(hi))):
            self.rows.setItem(r, c, QtWidgets.QTableWidgetItem(v))
        self.rows.item(r, 0).setData(QtCore.Qt.ItemDataRole.UserRole,
                                     normalize_segment_color(color))
        box = QtWidgets.QWidget()
        bl = QtWidgets.QHBoxLayout(box)
        bl.setContentsMargins(2, 0, 2, 0)
        bl.setSpacing(2)
        sw = QtWidgets.QToolButton(box, text="■", objectName="swatch")
        sw.setToolTip("Click to choose this segment's colour (table, plots, figures).")
        sw.setAutoRaise(True)
        sw.clicked.connect(lambda _c=False, b=sw: self._color_menu(self._row_of(b)))
        up = QtWidgets.QToolButton(box, text="▲", objectName="up")
        up.setToolTip("Move this segment up: the table, plots and exports follow its order.")
        up.clicked.connect(lambda _c=False, b=up: self.move_row(self._row_of(b), -1))
        dn = QtWidgets.QToolButton(box, text="▼", objectName="down")
        dn.setToolTip("Move this segment down: the table, plots and exports follow its order.")
        dn.clicked.connect(lambda _c=False, b=dn: self.move_row(self._row_of(b), 1))
        for w in (sw, up, dn):
            bl.addWidget(w)
        self.rows.setCellWidget(r, 3, box)
        self._refresh_row_controls()

    def _row_of(self, widget: QtWidgets.QWidget) -> int:
        """The row whose controls hold *widget* (-1: none)."""
        for i in range(self.rows.rowCount()):
            box = self.rows.cellWidget(i, 3)
            if box is not None and (widget is box or box.isAncestorOf(widget)):
                return i
        return -1

    def row_colors(self) -> "list[Optional[str]]":
        """Each row's colour as chosen (None: automatic, by its place)."""
        return [self.rows.item(i, 0).data(QtCore.Qt.ItemDataRole.UserRole)
                if self.rows.item(i, 0) else None for i in range(self.rows.rowCount())]

    def shown_colors(self) -> "list[str]":
        """The colours of the segments shown (their rows' choices)."""
        from ecg.app.compare_helpers import segment_colors
        return segment_colors(list(self.seg_colors) if self.seg_colors
                              else [None] * len(self.segs))

    def _refresh_row_controls(self) -> None:
        """Each row's swatch in its colour now, its ▲ / ▼ usable when it can
        move (not while a comparison is computed: its result lands in the
        order of the rows it was started from)."""
        from ecg.app.compare_helpers import segment_colors
        cols = segment_colors(self.row_colors())
        n = self.rows.rowCount()
        for i, c in enumerate(cols):
            box = self.rows.cellWidget(i, 3)
            if box is None:
                continue
            box.findChild(QtWidgets.QToolButton, "swatch").setStyleSheet(
                f"color: {c}; font-size: 14pt; border: none;")
            box.findChild(QtWidgets.QToolButton, "up").setEnabled(i > 0 and not self._inflight)
            box.findChild(QtWidgets.QToolButton, "down").setEnabled(
                i < n - 1 and not self._inflight)

    def _shown_follows_rows(self) -> bool:
        """The comparison shown is of these rows, one segment a row (none
        added or removed since, none being computed)."""
        return bool(self.segs) and not self._inflight and len(self.segs) == self.rows.rowCount()

    def _rows_as_typed(self) -> "list[tuple]":
        return [tuple((self.rows.item(i, c).text() if self.rows.item(i, c) else "")
                      for c in range(3)) + (self.row_colors()[i],)
                for i in range(self.rows.rowCount())]

    def move_row(self, k: int, d: int) -> None:
        """Row *k* one place up (*d* -1) or down (+1), keeping its colour;
        the comparison shown follows, not recomputed."""
        j = k + d
        n = self.rows.rowCount()
        if self._inflight or not (0 <= k < n and 0 <= j < n):
            return
        values = self._rows_as_typed()
        values[k], values[j] = values[j], values[k]
        follows = self._shown_follows_rows()
        self.set_rows(values)
        if follows:
            order = list(range(len(values)))
            order[k], order[j] = order[j], order[k]
            self.reorder_shown(order)

    def set_row_color(self, k: int, spec: "Optional[str]") -> None:
        """Row *k* in the colour *spec* (None: automatic); the table, plots
        and group Poincaré follow."""
        from ecg.app.compare_helpers import normalize_segment_color, segment_color_slots
        if not 0 <= k < self.rows.rowCount():
            return
        self.rows.item(k, 0).setData(QtCore.Qt.ItemDataRole.UserRole,
                                     normalize_segment_color(spec))
        self._refresh_row_controls()
        if self._shown_follows_rows():
            self.seg_colors = segment_color_slots(self.row_colors())
            res = self.win.recording.analysis.last_comparison
            if res is not None and res.segs is self.segs:
                res.colors = list(self.seg_colors)
            self.render()
            self.redraw_plot()
            self.group_refresh()

    def _color_menu(self, k: int) -> None:
        """The colours a row can take: the palette's, one of its own, or
        automatic (by its place)."""
        from ecg.app.compare_helpers import (SEG_PALETTE_N, color_value, segment_color,
                                             segment_color_slots)
        if not 0 <= k < self.rows.rowCount():
            return
        cur = self.row_colors()[k]
        menu = QtWidgets.QMenu(self)
        for p in range(SEG_PALETTE_N):
            spec = f"seg{p}"
            pix = QtGui.QPixmap(12, 12)
            pix.fill(QtGui.QColor(segment_color(p)))
            act = menu.addAction(QtGui.QIcon(pix), f"Colour {p + 1}")
            act.setCheckable(True)
            act.setChecked(cur == spec)
            act.triggered.connect(lambda _c=False, sp=spec: self.set_row_color(k, sp))
        menu.addSeparator()

        def _custom() -> None:
            init = color_value(segment_color_slots(self.row_colors())[k], k)
            got = QtWidgets.QColorDialog.getColor(QtGui.QColor(init), self,
                                                  f"Colour of segment {k + 1}")
            if got.isValid():
                self.set_row_color(k, got.name())
        other = menu.addAction("Other colour…")
        other.setCheckable(True)
        other.setChecked(bool(cur and cur.startswith("#")))
        other.triggered.connect(lambda _c=False: _custom())
        auto = menu.addAction("Automatic")
        auto.setCheckable(True)
        auto.setChecked(cur is None)
        auto.triggered.connect(lambda _c=False: self.set_row_color(k, None))
        box = self.rows.cellWidget(k, 3)
        menu.popup(box.mapToGlobal(QtCore.QPoint(0, box.height())) if box is not None
                   else QtGui.QCursor.pos())

    def reorder_shown(self, order: "list[int]") -> None:
        """The comparison shown in the order *order* (old indices, new
        order): segments, colours and windows move, a reference segment
        stays the reference; the block comparisons and flags follow it,
        the segment statistics are not recomputed."""
        from ecg.app.compare_helpers import segment_color_slots
        segs = self.segs
        if not segs or sorted(order) != list(range(len(segs))):
            return
        new_segs = [segs[i] for i in order]
        if isinstance(self.ref, int) and not isinstance(self.ref, bool) \
                and 0 <= self.ref < len(segs):
            self.ref = order.index(self.ref)
        cols = self.seg_colors or segment_color_slots([None] * len(segs))
        self.segs = new_segs
        self.seg_colors = [cols[i] for i in order]
        self._compare()
        a = self.win.recording.analysis
        run = a.last_comparison_run
        if run is not None and len(run["rows"]) == len(segs):
            run = {**run, "rows": [list(run["rows"][i]) for i in order]}
        res = a.last_comparison
        if res is not None and res.segs is segs:
            res.segs, res.cmps, res.flags = new_segs, self.cmps, self.flags
            res.comparators = list(self.comps)
            res.colors = list(self.seg_colors)
            a.last_comparison_run = run
        self._fill_ref_choices()
        self.render()
        self.redraw_plot()
        self.group_refresh()

    def read_rows(self) -> "list[tuple[str, float, float]]":
        out = []
        for i in range(self.rows.rowCount()):
            texts = [(self.rows.item(i, c).text() if self.rows.item(i, c) else "")
                     for c in range(3)]
            try:
                lo, hi = float(texts[1]), float(texts[2])
            except ValueError:
                raise ValueError(f"segment {i + 1}: invalid time") from None
            out.append((texts[0].strip() or f"Segment {chr(65 + i)}", lo, hi))
        return out

    def add_segment(self) -> None:
        """A new row after the last one (as long as the last, to the end);
        its times empty, to type, when no room is left after the last one
        (the default two halves fill the recording)."""
        n = self.rows.rowCount()
        if n >= MAX_SEGMENTS:
            return
        dur = self._duration()
        try:
            rows = self.read_rows()
            lo = rows[-1][2] if rows else 0.0
            length = (rows[-1][2] - rows[-1][1]) if rows else dur
        except ValueError:
            lo, length = 0.0, dur
        if dur and dur - lo < 1.0:
            self._append_row(f"Segment {chr(65 + n)}", None, None)
        else:
            self._append_row(f"Segment {chr(65 + n)}", lo, min(dur, lo + length) if dur else lo)
        self.btn_add.setEnabled(self.rows.rowCount() < MAX_SEGMENTS)

    def remove_segments(self) -> None:
        for r in sorted({i.row() for i in self.rows.selectedIndexes()}, reverse=True):
            if self.rows.rowCount() > 1:
                self.rows.removeRow(r)
        self._refresh_row_controls()
        self.btn_add.setEnabled(self.rows.rowCount() < MAX_SEGMENTS)

    def peaks_changed(self) -> None:
        """New peaks: the comparison is computed again on demand; new
        recording: the default two halves."""
        rec = self.win.recording
        ok = rec.detection.rpeaks_ok is not None and rec.signal.filtered is not None
        self.btn_run.setEnabled(ok)
        if ok:
            self.fill_markers()
        if ok and self.rows.rowCount() == 0:
            dur = self._duration()
            self.set_rows([("Segment A", 0.0, float(int(dur / 2))),
                           ("Segment B", float(int(dur / 2)), float(int(dur)))])
            # A new recording: Stim at found by the chosen configuration's
            # rule (a restored setup puts its own Stim at back afterwards).
            t = self._cfgs.get(self.cb_cfg.currentText())
            if not self.ed_stim.text().strip() and t is not None:
                self.stim_from_config(t)
        if self.segs:
            self._clear_results("The peaks changed — click Compare again.")
        elif ok:
            self.lbl_status.configure(text="")

    def file_opened(self) -> None:
        self.rows.setRowCount(0)
        self.ed_stim.clear()
        self._picked = {}
        self.cfg_say("")
        self.fill_markers()
        self._clear_results("Detect the peaks first.")
        self.btn_run.setEnabled(False)

    def _clear_results(self, status: str) -> None:
        self.segs = []
        self.seg_colors = []
        self.win.recording.analysis.last_comparison = None
        self.table.setRowCount(0)
        self.table.setColumnCount(0)
        self.lbl_dhr.setText("")
        self.lbl_blocks.setText("")
        self.lbl_flags.setText("")
        self.cb_ref.clear()
        self.plot.clear()
        for b in self.export_buttons:
            b.setEnabled(False)
        self.lbl_exp.setText("")
        self.lbl_status.configure(text=status)

    # ── Compare ─────────────────────────────────────────────
    def run(self, windows: "Optional[list]" = None, block_s: "Optional[float]" = None,
            measured: bool = False) -> None:
        """Compare the rows typed (or *windows* / *block_s*: the comparison
        a restored session showed). *measured*: the intervals were just
        measured for this run (not again, when that found none)."""
        rec, host = self.win.recording, self.win.figures
        s, d = rec.signal, rec.detection
        if s.filtered is None or d.rpeaks_ok is None:
            return
        dur = self._duration()
        if windows is None:
            try:
                windows = self.read_rows()
            except ValueError as exc:
                self.lbl_status.configure(text=f"⚠  {exc}", text_color="#C62828")
                return
        block_s = float(self.sp_block.value()) if block_s is None else float(block_s)
        for i, (_lbl, lo, hi) in enumerate(windows):
            if lo >= hi:
                self.lbl_status.configure(text=f"⚠  Segment {i + 1}: start ≥ end",
                                          text_color="#C62828")
                return
            if lo < 0 or hi > dur:
                self.lbl_status.configure(
                    text=f"⚠  Segment {i + 1}: outside recording ({dur:.1f} s)",
                    text_color="#C62828")
                return
        # The intervals not measured yet: measure them first (Morphology &
        # Intervals), then compare, with their PR / QRS and amplitudes.
        ivl = (rec.analysis.results or {}).get("intervals")
        if (not measured and rec.analysis.results is not None
                and "QRS_ms" not in getattr(ivl, "columns", ())):
            gen = self.win.generation
            if self.win.morphology.measure(then=lambda: self.run(windows, block_s, measured=True)
                                           if gen == self.win.generation else None):
                self.lbl_status.configure(text="Measuring the intervals first…")
                return
        ctl = host.analysis_ctrl
        rp = d.rpeaks_ok.copy()
        rr_lo, rr_hi = ctl.hrv_rr_bounds()
        vlf, lf, hf = ctl.get_freq_bands()
        # PR / QRS (and wave amplitudes) per segment once the intervals are
        # measured (median of the rows whose R peak is in the segment).
        seg_kw = dict(lf_band=lf, hf_band=hf, vlf_band=vlf, rr_min_ms=rr_lo, rr_max_ms=rr_hi,
                      breaks=ctl.hrv_breaks(rp), block_s=block_s,
                      intervals=(self.win.recording.analysis.results or {}).get("intervals"))
        self.btn_run.setEnabled(False)
        self.lbl_status.configure(text="Computing…")
        gen = self.win.generation
        from ecg.app.compare_helpers import segment_color_slots
        specs = self.row_colors()
        colors = (segment_color_slots(specs) if len(specs) == len(windows)
                  else segment_color_slots([None] * len(windows)))
        self._inflight = True
        self._refresh_row_controls()

        def _end() -> None:
            self._inflight = False
            self._refresh_row_controls()
            self.btn_run.setEnabled(self.win.recording.detection.rpeaks_ok is not None)
        self.win.run_job("Compare segments", run_segments, s.filtered, rp, s.fs, windows,
                         progress=False, peaks_bound=True, **seg_kw,
                         on_done=lambda segs: self._done(segs, windows, block_s, lf, hf, colors)
                         if gen == self.win.generation else None,
                         on_end=_end)

    def _fill_ref_choices(self) -> None:
        self._ref_opts: "dict[str, Any]" = {}
        for k, name in enumerate(segment_names(self.segs)):
            self._ref_opts[f"{name} (reference)"] = k
        if len(self.segs) > 2:
            self._ref_opts["Previous segment (pairwise)"] = PAIRWISE
        if len(self.segs) > 3:
            self._ref_opts["Pairs (2 vs 1, 4 vs 3, 6 vs 5)"] = PAIRS
        if self.ref not in self._ref_opts.values():
            self.ref = 0
        self.cb_ref.clear()
        self.cb_ref.addItems(list(self._ref_opts))
        self.cb_ref.setCurrentIndex(list(self._ref_opts.values()).index(self.ref))
        self.cb_ref.setEnabled(len(self.segs) > 1)

    def _done(self, segs: "list[dict]", windows, block_s: float, lf, hf,
              colors: "Optional[list[str]]" = None) -> None:
        """_on_done of the Tk tab."""
        from ecg.app.compare_helpers import segment_color_slots
        self.add_breathing(segs)
        self.segs = segs
        self.seg_colors = list(colors) if colors and len(colors) == len(segs) \
            else segment_color_slots([None] * len(segs))
        self._fill_ref_choices()
        self._compare()
        a = self.win.recording.analysis
        errs = [s["error"] for s in segs if s.get("error")]
        n_flag = sum(1 for f in self.flags if f)
        a.last_comparison = ComparisonResult(
            segs=segs, metrics=self.metrics_now(), cmps=self.cmps, flags=self.flags, template="",
            subject=self.win.subject(), filepath=self.win.recording.signal.filepath or "",
            event=None, artefact_margin_s=None, block_s=block_s, lf_band=tuple(lf),
            hf_band=tuple(hf), comparators=list(self.comps), colors=list(self.seg_colors))
        from ecg.experimental.respiration import peaks_basis
        a.last_comparison_basis = (self.win.recording.signal.filepath,
                                   peaks_basis(self.win.recording.detection.rpeaks_ok))
        a.last_comparison_intervals = (a.results or {}).get("intervals")
        a.last_comparison_run = {"rows": [[str(l), float(lo), float(hi)]
                                          for l, lo, hi in windows], "block_s": float(block_s)}
        for b in self.export_buttons:
            b.setEnabled(True)
        self.lbl_exp.setText("")
        if errs:
            self.lbl_status.configure(text=f"⚠  {errs[0]}", text_color="#C62828")
        else:
            withheld = [s["label"] for s in segs if s.get("freq_withheld_reason")]
            # LF too low for the window, RMSSD under what the sampling rate
            # can tell apart: said, the values kept.
            short = [s["label"] for s in segs if np.isfinite(s.get("lf_hf", np.nan))
                     and short_window_text(None, lf, s.get("duration_s"))]
            low = [s["label"] for s in segs
                   if rmssd_limit_text(None, s.get("rmssd"), s.get("fs_hz"))]
            self.lbl_status.configure(
                text="✓  " + "  ·  ".join(f"{s['label']}: {s['n_beats']} beats" for s in segs)
                     + (f"  ·  LF/HF withheld for {', '.join(withheld)}" if withheld else "")
                     + (f"  ·  ⚠ LF/HF uncertain for {', '.join(short)} "
                        f"(under {lf_min_duration_s(lf):.0f} s)" if short else "")
                     + (f"  ·  ⚠ RMSSD limited by the sampling rate for {', '.join(low)}"
                        if low else "")
                     + (f"  ·  ⚠ {n_flag} segment(s) to check" if n_flag else ""))
        self.render()
        self.redraw_plot()
        self.group_refresh()

    # ── the breaths of the Breathing tab ────────────────────
    def metrics_now(self) -> "list[tuple[str, str, str]]":
        """The table's metrics: the Breathing rows too once the segments
        carry them (breaths found on the Breathing tab)."""
        from ecg.experimental.breath_hr import COUPLING_METRICS
        from ecg.experimental.respiration import BREATH_METRICS
        out = list(METRICS) + segment_interval_metrics(self.segs)
        if any("br_n" in s for s in self.segs):
            out += list(BREATH_METRICS) + list(COUPLING_METRICS)
        return out

    def add_breathing(self, segs: "list[dict]") -> bool:
        """Each segment's breathing metrics and breathing rate, from the
        breaths of the Breathing tab when they were found on the current
        peaks; True when added (former ones are removed otherwise)."""
        from ecg.app.breathing_view import rate_trend
        from ecg.app.compare_helpers import BR_TRACE_KEYS
        from ecg.experimental import breath_hr as bh
        from ecg.experimental import respiration as resp
        an = self.win.recording.analysis
        br = an.breathing
        rp = self.win.recording.detection.rpeaks_ok
        ok = br is not None and self.win.breathing.is_current()
        if ok:
            from ecg.io.breathing_export import rr_options
            rr_opts = rr_options(self.win.figures)
            review = resp.exclusions(an)
            t_all, each_all = resp.rate_series(br, review)
            _t2, trend_all = rate_trend(br, review=review)
            fs = self.win.recording.signal.fs
        keys = [k for k, _n, _u in [*resp.BREATH_METRICS, *bh.COUPLING_METRICS]]
        for s in segs:
            for key in [*keys, *BR_TRACE_KEYS]:
                s.pop(key, None)
            if not ok:
                continue
            lo, hi = float(s.get("t_lo", 0.0)), float(s.get("t_hi", 0.0))
            m = (t_all >= lo) & (t_all < hi)
            s["t_br"], s["br_each"], s["br_trend"] = t_all[m], each_all[m], trend_all[m]
            s.update(resp.breath_metrics(br, lo, hi, review=review))
            if fs:
                try:
                    s.update(bh.coupling_metrics(bh.coupling(br, rp, float(fs), review, lo, hi,
                                                             **rr_opts)))
                except Exception as exc:     # the other rows stay
                    log.debug("compare: breathing coupling: %s", exc)
        return ok

    def breathing_changed(self) -> None:
        """New or edited breaths (Breathing tab): the last comparison's table
        gains or updates its Breathing rows."""
        if not self.segs:
            return
        self.add_breathing(self.segs)
        res = self.win.recording.analysis.last_comparison
        if res is not None:
            res.metrics = self.metrics_now()
        self.render()
        if self.cb_view.currentData() == "br":
            self.redraw_plot()

    def _compare(self) -> None:
        self.comps = reference_comparators(len(self.segs), self.ref)
        self.cmps = [compare_segments(self.segs[j], self.segs[k])
                     for j, k in comparison_pairs(self.comps)]
        self.flags = quality_flags(self.segs, None, comparators=self.comps)

    def _ref_picked(self, index: int) -> None:
        """A new reference: the comparisons, flags and table follow (the
        segment statistics are not recomputed)."""
        if not self.segs:
            return
        self.ref = list(self._ref_opts.values())[index]
        self._compare()
        res = self.win.recording.analysis.last_comparison
        if res is not None:
            res.cmps, res.flags, res.comparators = self.cmps, self.flags, list(self.comps)
        self.render()
        self.redraw_plot()

    # ── display ─────────────────────────────────────────────
    @staticmethod
    def _stats_lines(cmp: dict, seg_ref: dict, seg: dict) -> "tuple[str, str]":
        """The mean HR of the two segments; their block means (± SD, n) and
        the descriptive p."""
        hr = cmp["metrics"]["hr_mean"]

        def f(v) -> str:
            return f"{v:.1f}" if v is not None and np.isfinite(v) else "—"

        p = hr.get("p_descriptive")
        mean_hr = f"mean HR {f(seg_ref.get('hr_mean'))} → {f(seg.get('hr_mean'))} bpm"
        blocks = (f"{cmp['block_s']:g} s blocks {f(hr['mean_a'])} ± {f(hr['sd_a'])} → "
                  f"{f(hr['mean_b'])} ± {f(hr['sd_b'])} (n = {cmp['n_blocks_a']}, "
                  f"{cmp['n_blocks_b']})"
                  + (f" · p = {p:.3g}" if p is not None else " · too few blocks for a p"))
        return mean_hr, blocks

    def render(self) -> None:
        segs, comps = self.segs, self.comps
        names = segment_names(segs)
        pairs = comparison_pairs(comps)
        # The main measure first: one tile per comparison (Δ HR in bpm and
        # %, the two mean HR, the block statistics), side by side, three a row.
        from ecg.core.analysis import delta_hr
        p = theme.current()
        small = f"font-size:{QtWidgets.QApplication.font().pointSizeF() * 0.9:.1f}pt"
        tiles = []
        for c, (j, k) in zip(self.cmps, pairs):
            d_bpm, d_pct = delta_hr(segs[j], segs[k])
            if not np.isfinite(d_bpm):
                continue
            mean_hr, _blocks = self._stats_lines(c, segs[j], segs[k])
            tiles.append(
                f"<td style='padding:0 36px 8px 0; vertical-align:top'>"
                f"<span style='color:{p.MUTED}; {small}; font-weight:600'>Δ HR "
                f"{escape(names[k])} vs {escape(names[j])}</span><br>"
                f"<span style='font-size:15pt; font-weight:600'>{d_bpm:+.1f} bpm</span>"
                f"<span style='color:{p.MUTED}'>&nbsp; {d_pct:+.1f} %</span><br>"
                f"<span style='color:{p.MUTED}; {small}'>{escape(mean_hr)}</span></td>")
        rows = ["<tr>" + "".join(tiles[i:i + 3]) + "</tr>" for i in range(0, len(tiles), 3)]
        from ecg.app.compare_helpers import block_stats_text
        self.lbl_blocks.setText(block_stats_text(self.cmps, pairs, names))
        self.lbl_dhr.setText("<table cellspacing='0' cellpadding='0'>" + "".join(rows)
                             + "</table>" if tiles else "")
        single_ref = isinstance(comparators_reference(comps), int)
        self.cb_ref.setToolTip((comparators_caption(comps, names)
                                + ("; the reference column is marked (ref.)"
                                   if single_ref else "")) if len(segs) > 1 else "")
        self.help_stats.setToolTip(
            STATS_NOTE + ("\n\n" + segment_comparison_text(self.cmps[0]).split("\n", 1)[1]
                          if self.cmps else ""))
        # The segments' quality in one line; what each problem is, on hover.
        bad = [(name, fl) for name, fl in zip(names, self.flags) if fl]
        if not bad:
            self.lbl_flags.setText(f"<span style='color:{p.MUTED}; {small}'>"
                                   f"✓ Quality ok in every segment</span>")
            self.lbl_flags.setToolTip("")
        else:
            warn = theme.readable(p.ORANGE)
            self.lbl_flags.setText(
                f"<span style='color:{warn}; {small}'>Check the peaks in "
                f"{escape(', '.join(name for name, _fl in bad))}</span>"
                f"<span style='color:{p.MUTED}; {small}'>&nbsp; (hover for the details)</span>")
            self.lbl_flags.setToolTip("\n".join(f"{name}: " + "  ·  ".join(fl)
                                                 for name, fl in bad))
        seg_cols = self.shown_colors()
        heads, cols = ["Metric", "Unit"], []
        n = len(segs)
        for k in range(n):
            heads.append(names[k] + (" (ref.)" if comps[k] is None and n > 1 and single_ref
                                     else ""))
            cols.append((k, None))
            if comps[k] is not None:
                j = comps[k]
                heads.append("Δ %" if single_ref else f"Δ % vs {names[j][:18]}")
                cols.append((k, j))
        self.table.clear()
        self.table.setColumnCount(len(heads))
        self.table.setHorizontalHeaderLabels(heads)
        for c, (k, j) in enumerate(cols, start=2):
            if j is None:
                self.table.horizontalHeaderItem(c).setForeground(QtGui.QColor(seg_cols[k]))
        self.table.setRowCount(0)
        bold = QtGui.QFont()
        bold.setBold(True)
        for fam, items in by_family(self.metrics_now(), lambda m: family_of(m[1])):
            r = self.table.rowCount()
            self.table.insertRow(r)
            item = QtWidgets.QTableWidgetItem(fam.upper())
            item.setFont(bold)
            self.table.setItem(r, 0, item)
            self.table.setSpan(r, 0, 1, len(heads))
            for key, name, unit in items:
                r = self.table.rowCount()
                self.table.insertRow(r)
                self.table.setItem(r, 0, QtWidgets.QTableWidgetItem(name))
                self.table.setItem(r, 1, QtWidgets.QTableWidgetItem(unit))
                vals = [float(s.get(key, float("nan"))) for s in segs]
                for c, (k, j) in enumerate(cols, start=2):
                    text = fmt_value(key, vals[k]) if j is None else fmt_delta(vals[j], vals[k])
                    it = QtWidgets.QTableWidgetItem(text)
                    it.setTextAlignment(QtCore.Qt.AlignmentFlag.AlignRight
                                        | QtCore.Qt.AlignmentFlag.AlignVCenter)
                    self.table.setItem(r, c, it)
        self.table.resizeColumnsToContents()

    def redraw_plot(self) -> None:
        if not self.segs:
            return
        from ecg.app.compare_helpers import draw_rr_tachograms
        from ecg.app.poincare_figure import draw_poincare_set
        segs = self.segs
        colors = self.shown_colors()
        view = self.cb_view.currentData()
        if view == "poincare":
            n = len(segs)
            ncols = max(1, min(n, 4))           # _poincare_grid: at most 4 per row
            self.plot.update(lambda fig: draw_poincare_set(fig, segs, colors, jitter=self.jitter,
                                                           ncols=ncols))
        else:
            comps, names = list(self.comps), segment_names(segs)
            self.plot.update(lambda fig: draw_rr_tachograms(fig, segs, colors, comps, names,
                                                            quantity=view))

    # ── export ──────────────────────────────────────────────
    def _result(self) -> "Optional[ComparisonResult]":
        res = self.win.recording.analysis.last_comparison
        if res is None or not self.segs:
            QtWidgets.QMessageBox.warning(self, "No results", "Run the comparison first.")
            return None
        res.subject = self.win.subject()
        return res

    def _base_name(self) -> str:
        from datetime import datetime
        return f"{self.win.subject() or 'subject'}_segments_{datetime.now():%Y%m%d_%H%M%S}"

    def export_excel(self) -> None:
        from datetime import datetime
        res = self._result()
        if res is None:
            return
        path, _f = QtWidgets.QFileDialog.getSaveFileName(
            self, "Export the segment comparison", self._base_name() + ".xlsx",
            "Excel workbook (*.xlsx);;CSV (metric table) (*.csv);;All files (*)")
        if not path:
            return
        try:
            if path.lower().endswith(".csv"):
                write_csv(res, path)
            else:
                write_xlsx(res, path, exported_at=datetime.now().strftime("%Y-%m-%d %H:%M"))
        except Exception as exc:
            QtWidgets.QMessageBox.critical(self, "Export", str(exc))
            self.lbl_exp.setText(f"⚠  export failed: {exc}")
            return
        from pathlib import Path
        self.lbl_exp.setText(f"✓  saved → {Path(path).name}")

    def copy_table(self) -> None:
        res = self._result()
        if res is None:
            return
        QtWidgets.QApplication.clipboard().setText(comparison_tsv(res))
        self.lbl_exp.setText("✓  metric table copied — paste it into Excel or Prism")
