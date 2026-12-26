# -*- coding: utf-8 -*-
"""
ecg.qt.tabs.group_tab
---------------------
Group: the animals of one experiment, from a group table (.xlsx,
ecg.io.group_data), compared without groups, by group or by sex, on their
Pre/Post segments, their time course aligned on an annotation, their whole
recording or their event-locked results (ecg.io.group_compare); the figure
(ecg.app.group_tab_figure), the results table and the statistics workbook.

The analyses, the table's reading / writing and Add open recording are
those of the former Tk tab, with its defaults. The group needs no recording
open: it starts from an experiment (its saved sessions), from recordings
chosen one by one, or from a table saved before (Open Excel…); the Compare
segments files of each mouse can be added (Tom ECG Analysis 6.5.0). By
Condition pairs one animal's recordings across conditions; All vs reference
tests every segment against one.
"""
from __future__ import annotations

import logging
import math
import os
from typing import TYPE_CHECKING, Any, Optional

from PySide6 import QtCore, QtGui, QtWidgets

from ecg.io import group_compare as gc
from ecg.io import group_conditions as gcond
from ecg.io import group_data as gd
from ecg.io.subject_name import normalise_sex
from ecg.qt.figure_host import StatusLabel
from ecg.qt.widgets.shell import autohide, fit_table_height

if TYPE_CHECKING:
    from ecg.qt.main_window import MainWindow

ALL_EVENTS = "All events"
FIG_SIZE = (12.0, 4.6)


log = logging.getLogger("ecg")

class _Text:
    """A QLineEdit read as the Tk entry the tab's helpers take."""

    def __init__(self, edit: QtWidgets.QLineEdit) -> None:
        self.edit = edit

    def get(self) -> str:
        return self.edit.text()


class GroupTab(QtWidgets.QScrollArea):
    def __init__(self, window: "MainWindow") -> None:
        super().__init__(window)
        self.win = window
        self.setWidgetResizable(True)
        page = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(page)
        self.setWidget(page)
        lay.setContentsMargins(24, 16, 24, 16)
        lay.setSpacing(12)
        from ecg.qt.widgets.shell import page_header
        lay.addLayout(page_header('Group'))
        # Add open recording is the Tk tab's (TabGroupMixin), on the window's host.
        from ecg.app.group_helpers import group_lines_of_open_recording
        host = window.figures
        host._group_lines_of_open_recording = (
            lambda comparison=None: group_lines_of_open_recording(host, comparison))
        self.path = ""
        self.name = ""                  # a table from saved sessions: its project
        self.sheets: "Optional[dict]" = None
        self.animals = None
        self.res: "Optional[gc.GroupResult]" = None
        self._filling = False
        self.fig_all = True             # the figure: every segment (else the pair tested)
        self._review_dialog: "Optional[QtWidgets.QDialog]" = None

        def card(title: str) -> QtWidgets.QVBoxLayout:
            f = QtWidgets.QFrame(objectName="Card")
            fl = QtWidgets.QVBoxLayout(f)
            fl.addWidget(QtWidgets.QLabel(f"<b>{title}</b>"))
            lay.addWidget(f)
            return fl

        # ── Group table ──
        from ecg.app.group_helpers import GROUP_INTRO
        tl = card("Group table")
        intro = QtWidgets.QLabel(GROUP_INTRO)
        intro.setWordWrap(True)
        tl.addWidget(intro)
        self.lbl_rec = QtWidgets.QLabel("")
        self.lbl_rec.setWordWrap(True)
        self.lbl_rec.setProperty("muted", True)
        tl.addWidget(self.lbl_rec)
        # Three rows: where the table starts from, what is added to it, the
        # table itself.
        rows_of = {}
        for where, title in (("start", "Start from"), ("add", "Add to it"), ("table", "Table")):
            row = QtWidgets.QHBoxLayout()
            lbl = QtWidgets.QLabel(title)
            lbl.setProperty("muted", True)
            lbl.setMinimumWidth(80)
            row.addWidget(lbl)
            rows_of[where] = row
            tl.addLayout(row)
        self.buttons = {}
        for where, key, text, fn, tip in (
                ("start", "sessions", "From an experiment…", lambda: self.from_sessions(),
                 "Make the group from every saved session of an experiment (chosen when the "
                 "recording was opened: the Project of the Recording sheet), without "
                 "reopening the files and without an Excel file: whole-recording metrics, "
                 "time course, annotations, event-locked results and the segments. Save as "
                 "Excel… keeps it as a file."),
                ("start", "choose", "Choose recordings…", lambda: self.choose_recordings(),
                 "Tick the saved sessions to compare, one by one, whatever their experiment: "
                 "they are added to the table open, else make a new one (in memory: Save as "
                 "Excel… keeps it). Segments: each session's own rows, or one configuration "
                 "for every mouse."),
                ("start", "open", "Open Excel…", self.open_dialog,
                 "Open a group table (.xlsx) saved before: one animal per recording"),
                ("add", "segfiles", "Add segment files…", lambda: self.add_segment_files(),
                 "Add the Compare segments result of each mouse, exported as Excel "
                 "(Compare segments, Excel…, or the main export): one line per file in the "
                 "Group sheet. Their windows are checked: the same segments, as long and as "
                 "far apart as in the table (or the first file)."),
                ("add", "add", "Add open recording…", self.add_open,
                 "Write the recording open to the table: its whole-recording metrics and time "
                 "course (after Analyze), its annotations, its event-locked results and its "
                 "Compare segments result. A recording already in it is replaced; its group "
                 "stays."),
                ("table", "reload", "Reload", self.reload,
                 "Read the Excel file again (rows added since count)"),
                ("table", "save", "Save as Excel…", self.save_as,
                 "Write the table to a .xlsx file of your choice"),
                ("table", "close", "✕  Close", self.close_table,
                 "Close the table (the Excel file is kept as it is)")):
            b = QtWidgets.QPushButton(text)
            b.setToolTip(tip)
            b.clicked.connect(fn)
            rows_of[where].addWidget(b)
            self.buttons[key] = b
        for row in rows_of.values():
            row.addStretch(1)
        self.lbl_file = QtWidgets.QLabel("No group table open")
        self.lbl_file.setProperty("muted", True)
        self.lbl_file.setWordWrap(True)
        tl.addWidget(self.lbl_file)
        self.lbl_msg = StatusLabel("")
        self.lbl_msg.setWordWrap(True)
        tl.addWidget(autohide(self.lbl_msg))

        # ── Animals ──
        al = card("Animals")
        arow = QtWidgets.QHBoxLayout()
        arow.addStretch(1)
        self.btn_guess = QtWidgets.QPushButton("Conditions from file names")
        self.btn_guess.setToolTip(
            "For an animal recorded several times, the words of each file name that its other "
            "files do not have ('15 - STIM OPTO DMX' / '15 - STIM OPTO NA': DMX, NA) become "
            "the Condition of that recording. Only empty conditions are filled; check them, "
            "then choose By Condition.")
        self.btn_guess.clicked.connect(lambda: self.guess_conditions())
        arow.addWidget(self.btn_guess)
        al.addLayout(arow)
        self.tbl_animals = QtWidgets.QTableWidget(0, 8)
        self.tbl_animals.setHorizontalHeaderLabels(["Use", "Subject", "Sex", "Group",
                                                    "Condition", "File", "Data · QC", ""])
        self.tbl_animals.verticalHeader().setVisible(False)
        self.tbl_animals.horizontalHeader().setStretchLastSection(False)
        self.tbl_animals.horizontalHeader().setSectionResizeMode(
            5, QtWidgets.QHeaderView.ResizeMode.Stretch)           # File: the free width
        fit_table_height(self.tbl_animals, min_rows=2)
        al.addWidget(self.tbl_animals)
        hint = QtWidgets.QLabel("Group: type a name (Control, CNO…) or pick one. Condition: "
                                "when one animal is recorded several times (two drugs, two "
                                "days), the condition of each recording (DMX, NA…); By "
                                "Condition pairs them by animal. Sex comes from the file name "
                                "or the Recording sheet. Unticked animals are left out of "
                                "every analysis. Saved in the table.")
        hint.setProperty("muted", True)
        hint.setWordWrap(True)
        al.addWidget(hint)

        # ── Compare ──
        cl = card("Compare")
        form = QtWidgets.QHBoxLayout()
        form.addWidget(QtWidgets.QLabel("By"))
        self.cb_by = QtWidgets.QComboBox()
        self.cb_by.addItems([*gc.BY_CHOICES, gcond.BY_CONDITION])
        self.cb_by.setCurrentText(gc.BY_GROUP)
        form.addWidget(self.cb_by)
        form.addWidget(QtWidgets.QLabel("Analysis"))
        self.cb_an = QtWidgets.QComboBox()
        self.cb_an.addItems(list(gc.ANALYSES))
        form.addWidget(self.cb_an)
        form.addStretch(1)
        cl.addLayout(form)
        self.opts = QtWidgets.QStackedWidget()
        cl.addWidget(self.opts)

        def hbox() -> "tuple[QtWidgets.QWidget, QtWidgets.QHBoxLayout]":
            w = QtWidgets.QWidget()
            h = QtWidgets.QHBoxLayout(w)
            h.setContentsMargins(0, 0, 0, 0)
            return w, h

        w, h = hbox()                                           # Pre/Post segments
        self.cb_pairs = QtWidgets.QComboBox()
        self.cb_pairs.addItems(list(gc.PAIRS_CHOICES))
        self.cb_pairs.setToolTip(
            "One pair: the two segments chosen. All vs reference: every segment against the "
            "reference chosen (Pre / Stim / Post: Stim vs Pre and Post vs Pre), with the "
            "Friedman / RM ANOVA over all of them. All pairs: every consecutive pair of "
            "segments of the table (B vs A, D vs C, F vs E: Pre / Post 1, 5, 10 min), Holm "
            "within each pair; an odd last segment is left out")
        h.addWidget(self.cb_pairs)
        self.lbl_cmp = QtWidgets.QLabel("Compare")
        h.addWidget(self.lbl_cmp)
        self.cb_a = QtWidgets.QComboBox()
        self.cb_b = QtWidgets.QComboBox()
        h.addWidget(self.cb_a)
        self.lbl_vs = QtWidgets.QLabel("vs")
        h.addWidget(self.lbl_vs)
        h.addWidget(self.cb_b)
        self.chk_pct = QtWidgets.QCheckBox("Δ % of reference")
        self.chk_pct.setToolTip(
            "All vs reference: each animal's change as a % of its own reference segment, "
            "100 × (segment − reference) / reference, for the comparisons, the between-group "
            "tests, the figure and extra Prism tables. The Friedman / RM ANOVA stay on the "
            "values")
        h.addWidget(self.chk_pct)
        self.chk_leave = QtWidgets.QCheckBox("Leave out rows to check")
        self.chk_leave.setChecked(True)
        h.addWidget(self.chk_leave)
        self.chk_all_seg = QtWidgets.QCheckBox("All metrics")
        h.addWidget(self.chk_all_seg)
        h.addStretch(1)
        self.opts.addWidget(w)
        w, h = hbox()                                           # Time course
        h.addWidget(QtWidgets.QLabel("Time 0"))
        self.cb_stim = QtWidgets.QComboBox()
        self.cb_stim.setMinimumWidth(160)
        h.addWidget(self.cb_stim)
        h.addWidget(QtWidgets.QLabel("Metric"))
        self.cb_tcm = QtWidgets.QComboBox()
        self.cb_tcm.addItems(list(gd.TC_METRICS))
        self.cb_tcm.setCurrentText("HR")
        h.addWidget(self.cb_tcm)
        self.ed = {}
        for key, label, val in (("bin", "bins (s)", "60"), ("from", "from", "-10"),
                                ("to", "to", "30"), ("w0", "min · test window", "0"),
                                ("w1", "–", "5")):
            h.addWidget(QtWidgets.QLabel(label))
            e = QtWidgets.QLineEdit(val)
            e.setMaximumWidth(60)
            e.editingFinished.connect(self.changed)
            h.addWidget(e)
            self.ed[key] = e
        h.addWidget(QtWidgets.QLabel("min vs pre"))
        self.chk_delta = QtWidgets.QCheckBox("Δ from baseline")
        self.chk_delta.setChecked(True)
        h.addWidget(self.chk_delta)
        self.chk_lines = QtWidgets.QCheckBox("Each animal")
        h.addWidget(self.chk_lines)
        h.addStretch(1)
        self.opts.addWidget(w)
        w, h = hbox()                                           # Whole recording
        self.chk_all_wh = QtWidgets.QCheckBox("All metrics")
        h.addWidget(self.chk_all_wh)
        h.addStretch(1)
        self.opts.addWidget(w)
        w, h = hbox()                                           # Event-locked
        h.addWidget(QtWidgets.QLabel("Events"))
        self.cb_ev = QtWidgets.QComboBox()
        self.cb_ev.setMinimumWidth(160)
        h.addWidget(self.cb_ev)
        h.addWidget(QtWidgets.QLabel("Configuration"))
        self.cb_cfg = QtWidgets.QComboBox()
        self.cb_cfg.setMinimumWidth(160)
        h.addWidget(self.cb_cfg)
        self.chk_all_ev = QtWidgets.QCheckBox("All metrics")
        h.addWidget(self.chk_all_ev)
        h.addStretch(1)
        self.opts.addWidget(w)
        self._all_checks = (self.chk_all_seg, self.chk_all_wh, self.chk_all_ev)

        # ── Figure ──
        fl = card("Figure")
        frow = QtWidgets.QHBoxLayout()
        # With three segments or more: the pair the tests are on, or every
        # segment at once (group mean ± SEM of each, in order).
        from ecg.app.group_helpers import FIG_ALL_SEGMENTS, FIG_PAIR
        self.cb_fig_view = QtWidgets.QComboBox()
        self.cb_fig_view.addItems([FIG_PAIR, FIG_ALL_SEGMENTS])
        self.cb_fig_view.setCurrentText(FIG_ALL_SEGMENTS)
        self.cb_fig_view.setToolTip(
            "With three segments or more: the pair the tests are on, or every segment of the "
            "table at once (the group mean ± SEM of each, a thin line per animal). The tests "
            "stay those of the pair(s).")
        self.cb_fig_view.setVisible(False)
        self.cb_fig_view.currentTextChanged.connect(self._fig_view)
        frow.addWidget(self.cb_fig_view)
        frow.addStretch(1)
        self.cb_fm = QtWidgets.QComboBox()
        self.cb_fm.setMinimumWidth(240)
        self.cb_fm.setVisible(False)
        frow.addWidget(self.cb_fm)
        fl.addLayout(frow)
        self.slot = window.figures.slot("group_tab", page, *FIG_SIZE)
        self.slot.setMinimumHeight(400)
        fl.addWidget(self.slot)

        # ── Results ──
        rl = card("Results")
        self.tbl_res = QtWidgets.QTableWidget(0, 0)
        self.tbl_res.verticalHeader().setVisible(False)
        self.tbl_res.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tbl_res.setVisible(False)
        rl.addWidget(self.tbl_res)
        self.lbl_notes = QtWidgets.QLabel("")
        self.lbl_notes.setWordWrap(True)
        rl.addWidget(self.lbl_notes)
        brow = QtWidgets.QHBoxLayout()
        self.btn_stats = QtWidgets.QPushButton("Save statistics…")
        self.btn_stats.clicked.connect(self.save_stats)
        self.btn_fig = QtWidgets.QPushButton("Save figure…")
        self.btn_fig.clicked.connect(self.save_figure)
        self.btn_prism = QtWidgets.QPushButton("Prism…")
        self.btn_prism.setProperty("action", True)
        self.btn_prism.setToolTip("GraphPad Prism: per group one table per metric (one row per "
                                  "animal), the changes by group, the time course as XY tables; "
                                  "new file or poured into your template")
        from ecg.qt.tabs.compare_more import bind_prism_button
        bind_prism_button(self.btn_prism, lambda: self.prism_new(),
                          lambda tpl=None: self.prism_fill(tpl),
                          lambda: self.win.compare.last_prism_template())
        self.btn_stats.setToolTip("Excel: the results table, every number behind it (means, "
                                  "SEM, n, tests, Holm), the ANOVA, the per-animal values and "
                                  "the settings")
        brow.addWidget(self.btn_stats)
        brow.addWidget(self.btn_prism)
        brow.addWidget(self.btn_fig)
        self.lbl_out = StatusLabel("")
        brow.addWidget(self.lbl_out, 1)
        rl.addLayout(brow)
        lay.addStretch(1)

        for cb in (self.cb_by, self.cb_pairs, self.cb_a, self.cb_b, self.cb_stim, self.cb_tcm,
                   self.cb_ev, self.cb_cfg):
            cb.currentIndexChanged.connect(lambda *_a: self.changed())
        for chk in (self.chk_leave, self.chk_delta, self.chk_lines, self.chk_pct) \
                + self._all_checks:
            chk.toggled.connect(lambda *_a: self.changed())
        self.cb_an.currentIndexChanged.connect(self._analysis_changed)
        self.cb_fm.currentIndexChanged.connect(lambda *_a: self.draw())
        self.show_sheets(None)

    # ── the table ───────────────────────────────────────────
    def say(self, text: str, ok: bool = True) -> None:
        self.lbl_msg.configure(text=text, text_color=None if ok else "#E65100")

    def table_name(self) -> str:
        if self.path:
            return os.path.basename(self.path)
        return f"{self.name} (not saved)" if self.name else "group (not saved)"

    def load(self, path: str) -> bool:
        try:
            sheets = gd.read_sheets(path)
        except Exception as exc:
            QtWidgets.QMessageBox.critical(self, "Group table", f"{os.path.basename(path)}: {exc}")
            return False
        self.path = path
        self.name = ""
        self.show_sheets(sheets)
        return True

    def _configs(self) -> "dict[str, Any]":
        """The Compare segments configurations, by name."""
        from ecg.core import segment_plan as sp
        try:
            return {t.name: t for t in sp.user_templates(sp.TEMPLATES_PATH)}
        except Exception as exc:
            log.warning("configurations not read: %s", exc)
            return {}

    def _bands(self) -> Any:
        return self.win.figures.analysis_ctrl.get_freq_bands()

    def ask_project(self, names: "list[str]", configs: "list[str]"
                    ) -> "Optional[tuple[str, str]]":
        """The experiment to load and its segments (group_sessions.AS_SAVED:
        each session's own rows; else a configuration's name), chosen in a
        small dialog; None when cancelled."""
        from ecg.io.group_sessions import AS_SAVED
        dlg = QtWidgets.QDialog(self)
        dlg.setWindowTitle("Group from an experiment")
        v = QtWidgets.QVBoxLayout(dlg)
        lbl = QtWidgets.QLabel("Every saved session of the experiment (one per recording) "
                               "makes the group (Save as Excel… keeps it as a file):")
        lbl.setWordWrap(True)
        v.addWidget(lbl)
        cb = QtWidgets.QComboBox()
        cb.addItems(names)
        v.addWidget(cb)
        lbl2 = QtWidgets.QLabel("Segments: each session's own Compare segments rows, or a "
                                "configuration placed at each session's stim (its annotation, "
                                "else its Stim at):")
        lbl2.setWordWrap(True)
        v.addWidget(lbl2)
        cb_seg = QtWidgets.QComboBox()
        cb_seg.addItems([AS_SAVED, *configs])
        v.addWidget(cb_seg)
        bb = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Ok
                                        | QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        bb.button(QtWidgets.QDialogButtonBox.StandardButton.Ok).setText("Load")
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        v.addWidget(bb)
        if dlg.exec() != QtWidgets.QDialog.DialogCode.Accepted:
            return None
        return cb.currentText(), cb_seg.currentText()

    def from_sessions(self, project: "Optional[str]" = None,
                      segments: "Optional[str]" = None) -> None:
        """The group of every saved session of an experiment (project_sheets),
        held in memory, with each session's segments (*segments*: AS_SAVED,
        its own rows, or a configuration's name placed at its stim)."""
        from ecg.io import db
        from ecg.io import experiments as ex
        from ecg.io.group_sessions import AS_SAVED
        from ecg.app.group_helpers import project_sheets
        cfgs = self._configs()
        if project is None:
            names = db.project_names()
            if not names:
                QtWidgets.QMessageBox.information(
                    self, "Group from an experiment",
                    "No saved session has a project name yet: choose the experiment when a "
                    "recording is opened (or click its name in the header), or type it in "
                    "the Recording sheet (Recording… → Project), and Save session for each "
                    "recording.")
                return
            # The experiments of this computer first, the last used first.
            order = [e.name for e in ex.known()]
            low = {n.strip().casefold(): n for n in names}
            names = ([low.pop(o.strip().casefold()) for o in order
                      if o.strip().casefold() in low]
                     + sorted(low.values(), key=str.casefold))
            picked = self.ask_project(names, list(cfgs))
            if not picked:
                return
            project, segments = picked
        review: "list[dict]" = []
        try:
            sheets, added, skipped = project_sheets(
                project, cfgs.get(segments or AS_SAVED), self._bands(), review)
        except Exception as exc:
            QtWidgets.QMessageBox.critical(self, "Group from an experiment", str(exc))
            return
        if not added:
            text = f"⚠  {project}: no saved session could be used"
            if skipped:
                text += "  ·  " + "; ".join(skipped)
            self.say(text, ok=False)
            return
        self.path, self.name = "", project
        self.show_sheets(sheets)
        n_seg = sum(1 for r in review if r["ok"])
        text = (f"✓  {project}: {len(added)} recording{'s' if len(added) != 1 else ''} from "
                f"the saved sessions, {n_seg} with segments (in memory: Save as Excel… to "
                "keep it)")
        if skipped:
            text += "  ·  left out: " + "; ".join(skipped)
        no_seg = [r for r in review if not r["ok"] or r["notes"]]
        self.say(text, ok=not skipped and not no_seg)
        if review:
            self.show_review(f"{project}: segments from the saved sessions", review)

    def show_review(self, title: str, review: "list[dict]") -> None:
        """What was done with each recording or file: its segments (from
        where, or why none) and the notes, to check before the analysis."""
        from ecg.qt import theme
        p = theme.current()
        dlg = QtWidgets.QDialog(self)
        dlg.setWindowTitle(title)
        v = QtWidgets.QVBoxLayout(dlg)
        t = QtWidgets.QTableWidget(len(review), 3)
        t.setHorizontalHeaderLabels(["Subject", "File", "Segments"])
        t.verticalHeader().setVisible(False)
        t.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        t.horizontalHeader().setSectionResizeMode(2, QtWidgets.QHeaderView.ResizeMode.Stretch)
        for i, r in enumerate(review):
            text = r["segments"] + ("  ·  ⚠ " + "; ".join(r["notes"]) if r["notes"] else "")
            seg = QtWidgets.QTableWidgetItem(("✓  " if r["ok"] else "⚠  ") + text)
            seg.setForeground(QtGui.QColor(theme.readable(
                p.GREEN if r["ok"] and not r["notes"] else p.ORANGE)))
            seg.setToolTip(text)
            t.setItem(i, 0, QtWidgets.QTableWidgetItem(str(r["subject"])))
            t.setItem(i, 1, QtWidgets.QTableWidgetItem(str(r["file"])))
            t.setItem(i, 2, seg)
        t.resizeColumnsToContents()
        v.addWidget(t)
        bb = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Ok)
        bb.accepted.connect(dlg.accept)
        v.addWidget(bb)
        dlg.resize(760, min(460, 120 + 30 * len(review)))
        self._review_dialog = dlg
        dlg.show()

    def ask_recordings(self, recs: "list[dict]", configs: "list[str]"
                       ) -> "Optional[tuple[list[str], str]]":
        """The saved sessions to add, ticked one by one (a filter narrows the
        list): (their file paths, segments choice: AS_SAVED or a
        configuration's name); None when cancelled or none ticked."""
        from ecg.io.group_sessions import AS_SAVED
        from ecg.app.group_helpers import recording_choice_text
        dlg = QtWidgets.QDialog(self)
        dlg.setWindowTitle("Group: choose recordings")
        v = QtWidgets.QVBoxLayout(dlg)
        lbl = QtWidgets.QLabel("Tick the recordings to compare: their saved sessions are read, "
                               "without opening the files.")
        lbl.setWordWrap(True)
        v.addWidget(lbl)
        top = QtWidgets.QHBoxLayout()
        ent = QtWidgets.QLineEdit()
        ent.setPlaceholderText("Filter (file or experiment)")
        top.addWidget(ent)
        b_all = QtWidgets.QPushButton("All shown")
        b_none = QtWidgets.QPushButton("None")
        top.addWidget(b_all)
        top.addWidget(b_none)
        lbl_n = QtWidgets.QLabel("")
        lbl_n.setProperty("muted", True)
        top.addWidget(lbl_n)
        v.addLayout(top)
        lst = QtWidgets.QListWidget()
        for rec in recs:
            it = QtWidgets.QListWidgetItem(recording_choice_text(rec))
            it.setFlags(it.flags() | QtCore.Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(QtCore.Qt.CheckState.Unchecked)
            it.setData(QtCore.Qt.ItemDataRole.UserRole, str(rec.get("filepath") or ""))
            lst.addItem(it)
        v.addWidget(lst)

        def _count(*_a: Any) -> None:
            n = sum(lst.item(i).checkState() == QtCore.Qt.CheckState.Checked
                    for i in range(lst.count()))
            lbl_n.setText(f"{n} ticked")

        def _filter(text: str) -> None:
            q = text.strip().casefold()
            for i in range(lst.count()):
                lst.item(i).setHidden(bool(q) and q not in lst.item(i).text().casefold())

        def _all(on: bool) -> None:
            for i in range(lst.count()):
                if not lst.item(i).isHidden():
                    lst.item(i).setCheckState(QtCore.Qt.CheckState.Checked if on
                                              else QtCore.Qt.CheckState.Unchecked)
        lst.itemChanged.connect(_count)
        ent.textChanged.connect(_filter)
        b_all.clicked.connect(lambda: _all(True))
        b_none.clicked.connect(lambda: _all(False))
        _count()
        lbl2 = QtWidgets.QLabel("Segments: each session's own Compare segments rows, or one "
                                "configuration placed at each session's stim (the same windows "
                                "for every mouse):")
        lbl2.setWordWrap(True)
        v.addWidget(lbl2)
        cb_seg = QtWidgets.QComboBox()
        cb_seg.addItems([AS_SAVED, *configs])
        v.addWidget(cb_seg)
        bb = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Ok
                                        | QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        bb.button(QtWidgets.QDialogButtonBox.StandardButton.Ok).setText("Add")
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        v.addWidget(bb)
        dlg.resize(600, 480)
        if dlg.exec() != QtWidgets.QDialog.DialogCode.Accepted:
            return None
        paths = [lst.item(i).data(QtCore.Qt.ItemDataRole.UserRole) for i in range(lst.count())
                 if lst.item(i).checkState() == QtCore.Qt.CheckState.Checked]
        return (paths, cb_seg.currentText()) if paths else None

    def _add_items(self, items: "list") -> "Optional[int]":
        """Put *items* ((subject, sex, file, lines)) in the table open (its
        file rewritten once), else in a new table held in memory. The animals
        in the table, or None when it could not be written."""
        if self.sheets is not None and self.path:
            try:
                n, _rep = gd.add_recordings(self.path, items)
            except Exception as exc:
                QtWidgets.QMessageBox.critical(self, "Group table", str(exc))
                return None
            self.load(self.path)
            return n
        sheets = self.sheets if self.sheets is not None else {}
        if self.sheets is None:
            self.path, self.name = "", "group"
        for subject, sex, fp, lines in items:
            gd.add_to_sheets(sheets, subject, sex, fp, lines)
        self.show_sheets(sheets)
        return len(sheets.get(gd.SHEET_ANIMALS, ()))

    def choose_recordings(self, paths: "Optional[list[str]]" = None,
                          segments: "Optional[str]" = None) -> None:
        """Saved sessions ticked one by one, whatever their experiment, added
        to the table open (else a new one in memory)."""
        from ecg.io import db
        from ecg.io.group_sessions import AS_SAVED
        from ecg.app.group_helpers import recordings_items
        cfgs = self._configs()
        if paths is None:
            recs = [r for r in db.recent_recordings(limit=5000) if r.get("filepath")]
            if not recs:
                QtWidgets.QMessageBox.information(
                    self, "Group: choose recordings",
                    "No saved session yet: open a recording, analyse it and Save Session.")
                return
            picked = self.ask_recordings(recs, list(cfgs))
            if not picked:
                return
            paths, segments = picked
        review: "list[dict]" = []
        try:
            items, added, skipped = recordings_items(
                paths, cfgs.get(segments) if segments not in (None, AS_SAVED) else None,
                self._bands(), review)
        except Exception as exc:
            QtWidgets.QMessageBox.critical(self, "Group: choose recordings", str(exc))
            return
        if not items:
            self.say("⚠  no saved session could be used"
                     + ("  ·  " + "; ".join(skipped) if skipped else ""), ok=False)
            return
        n = self._add_items(items)
        if n is None:
            return
        text = (f"✓  {len(added)} recording{'s' if len(added) != 1 else ''} added to "
                f"{self.table_name()} ({n} animals)")
        if skipped:
            text += "  ·  left out: " + "; ".join(skipped)
        no_seg = [r for r in review if not r["ok"] or r["notes"]]
        self.say(text, ok=not skipped and not no_seg)
        if review:
            self.show_review("Chosen recordings", review)

    def add_segment_files(self, paths: "Optional[list[str]]" = None) -> None:
        """The Compare segments result of each mouse, exported as Excel, into
        the Group sheet; files whose windows differ from the table's said."""
        from ecg.io import segment_import as si
        if paths is None:
            paths, _f = QtWidgets.QFileDialog.getOpenFileNames(
                self, "Compare segments results of each mouse (Excel)",
                os.path.dirname(self.path), "Excel workbook (*.xlsx);;All files (*)")
            if not paths:
                return
        seg = (self.sheets or {}).get(gd.SHEET_SEGMENTS)
        files, left = si.read_segment_files(list(paths), seg)
        if files:
            n = self._add_items([(f.subject, f.sex, f.file, {gd.SHEET_SEGMENTS: f.line})
                                 for f in files])
            if n is None:
                return
            warn = sum(1 for f in files if f.notes)
            text = (f"✓  {len(files)} segment file{'s' if len(files) != 1 else ''} added to "
                    f"{self.table_name()} ({n} animals)")
            if warn:
                text += f"  ·  ⚠ {warn} with other windows: see the list"
            if left:
                text += f"  ·  {len(left)} left out"
            self.say(text, ok=not warn and not left)
        else:
            self.say("⚠  no Compare segments result in " + "; ".join(left), ok=False)
        if left or any(f.notes for f in files):
            review = [{"subject": f.subject, "file": os.path.basename(f.path),
                       "segments": f"{len(f.windows)} segments: "
                                   + ", ".join(t for t, _lo, _hi in f.windows),
                       "ok": True, "notes": f.notes} for f in files]
            review += [{"subject": "—", "file": text.split(": ", 1)[0],
                        "segments": text.split(": ", 1)[-1], "ok": False, "notes": []}
                       for text in left]
            self.show_review("Segment files", review)

    def guess_conditions(self) -> None:
        """The Condition of each recording of an animal recorded several
        times, from the words of its file name the others lack (empty ones
        only)."""
        an = self.animals
        if an is None or self.sheets is None:
            self.say("Open a group table first", ok=False)
            return
        guess = gcond.guess_conditions(an)
        if not guess:
            self.say("No condition to guess: no subject has several recordings with an empty "
                     "Condition whose file names tell them apart. Type them in Animals.",
                     ok=False)
            return
        if "condition" not in an.columns:
            an["condition"] = ""
        for (s_, f_), c_ in guess.items():
            an.loc[(an["subject"] == s_) & (an["file"] == f_), "condition"] = c_
        self.sheets[gd.SHEET_ANIMALS] = an[list(gd.ANIMAL_COLUMNS)].copy()
        found = sorted(set(guess.values()), key=str.casefold)
        self.persist(f"Condition of {len(guess)} recordings from their file names "
                     f"({', '.join(found)}): check them")
        self._refresh_animals()
        self.changed(keep_msg=True)

    def recording_changed(self) -> None:
        """A recording opened or closed: Add open recording… and the intro's
        line follow (the group itself needs none)."""
        from ecg.app.group_helpers import recording_line, recording_open_name
        rec = recording_open_name(self.win.figures)
        self.buttons["add"].setEnabled(bool(rec))
        self.lbl_rec.setText(recording_line(rec))

    def open_dialog(self) -> None:
        path, _f = QtWidgets.QFileDialog.getOpenFileName(
            self, "Open a group table", os.path.dirname(self.path),
            "Excel workbook (*.xlsx);;All files (*)")
        if path:
            self.load(path)

    def reload(self) -> None:
        if self.path:
            self.load(self.path)

    def show_sheets(self, sheets: "Optional[dict]") -> None:
        self.sheets = sheets
        self.animals = None if sheets is None else gd.animals_frame(sheets)
        self.res = None
        self._summary()
        self._refresh_animals()
        self._fill_choices()
        have = sheets is not None
        for key, on in (("reload", bool(self.path)), ("save", have), ("close", have)):
            self.buttons[key].setEnabled(on)
        self.btn_guess.setEnabled(have)
        self.recording_changed()
        self.changed()

    def _summary(self) -> None:
        an = self.animals
        if an is None:
            self.lbl_file.setText("No group table open")
            return
        nm, nf = int((an["sex"] == "M").sum()), int((an["sex"] == "F").sum())
        groups = an.loc[an["group"].astype(str) != "", "group"].value_counts()
        parts = [self.table_name(), f"{len(an)} animals", f"{nf} F / {nm} M"]
        if len(groups):
            parts.append(", ".join(f"{g} {n}" for g, n in groups.items()))
        sheets = self.sheets or {}
        kinds = [n for n, k in (("segments", gd.SHEET_SEGMENTS), ("whole", gd.SHEET_WHOLE),
                                ("time course", gd.SHEET_TIME), ("events", gd.SHEET_EVENTS))
                 if k in sheets and len(sheets[k])]
        parts.append(", ".join(kinds) or "no data yet")
        self.lbl_file.setText("  ·  ".join(parts))

    def _refresh_animals(self) -> None:
        t = self.tbl_animals
        t.setRowCount(0)
        an = self.animals
        if an is None or an.empty:
            fit_table_height(t, min_rows=2)
            return
        groups = sorted({str(g) for g in an["group"] if str(g)}, key=str.casefold)
        conds = sorted({str(c) for c in (an["condition"] if "condition" in an.columns else [])
                        if str(c)}, key=str.casefold)
        for i, (_, r) in enumerate(an.iterrows()):
            key = (r["subject"], r["file"])
            t.insertRow(i)
            chk = QtWidgets.QCheckBox()
            chk.setChecked(bool(r["use"]))
            chk.toggled.connect(lambda on, k=key: self.set_animal(k, "use", on))
            t.setCellWidget(i, 0, chk)
            t.setItem(i, 1, QtWidgets.QTableWidgetItem(str(r["subject"])))
            sex = QtWidgets.QComboBox()
            sex.addItems(["M", "F", ""])
            sex.setCurrentText(str(r["sex"]))
            sex.currentTextChanged.connect(lambda v, k=key: self.set_animal(k, "sex", v))
            t.setCellWidget(i, 2, sex)
            grp = QtWidgets.QComboBox()
            grp.setEditable(True)
            grp.addItems(groups or [""])
            grp.setCurrentText(str(r["group"]))
            grp.lineEdit().editingFinished.connect(
                lambda k=key, c=grp: self.set_animal(k, "group", c.currentText()))
            grp.activated.connect(lambda _i, k=key, c=grp: self.set_animal(k, "group",
                                                                          c.currentText()))
            t.setCellWidget(i, 3, grp)
            cond = QtWidgets.QComboBox()
            cond.setEditable(True)
            cond.addItems(conds or [""])
            cond.setCurrentText(str(r.get("condition", "") or ""))
            cond.lineEdit().editingFinished.connect(
                lambda k=key, c=cond: self.set_animal(k, "condition", c.currentText()))
            cond.activated.connect(lambda _i, k=key, c=cond: self.set_animal(
                k, "condition", c.currentText()))
            t.setCellWidget(i, 4, cond)
            t.setItem(i, 5, QtWidgets.QTableWidgetItem(str(r["file"])))
            t.setItem(i, 6, QtWidgets.QTableWidgetItem(gd.data_text(r)))
            rm = QtWidgets.QPushButton("✕")
            rm.setToolTip("Remove this recording from the group table (every sheet)")
            rm.clicked.connect(lambda _c=False, k=key: self.remove_animal(k))
            t.setCellWidget(i, 7, rm)
        t.resizeColumnsToContents()
        t.resizeRowsToContents()
        fit_table_height(t, min_rows=2, max_px=420)

    def persist(self, what: str) -> bool:
        if not self.path:
            self.say(f"✓  {what} (in memory: Save as Excel… to keep it)")
            return True
        try:
            gd.write_sheets(self.path, self.sheets)
        except Exception as exc:
            self.say(f"⚠  Not saved in {os.path.basename(self.path)}: {exc} "
                     "(is it open in Excel?)", ok=False)
            return False
        self.say(f"✓  {what} saved")
        return True

    def set_animal(self, key: "tuple[str, str]", field_: str, value: Any) -> None:
        an = self.animals
        if an is None:
            return
        if field_ == "sex":
            value = normalise_sex(value)
        elif field_ in ("group", "condition"):
            value = str(value).strip()
        if field_ not in an.columns:
            an[field_] = ""
        m = (an["subject"] == key[0]) & (an["file"] == key[1])
        if not m.any() or an.loc[m, field_].iloc[0] == value:
            return
        an.loc[m, field_] = value
        self.sheets[gd.SHEET_ANIMALS] = an[list(gd.ANIMAL_COLUMNS)].copy()
        self.persist(f"{key[0]}: {field_}")
        self._summary()
        if field_ in ("group", "condition"):
            QtCore.QTimer.singleShot(0, self._refresh_animals)
        self.changed(keep_msg=True)

    def remove_animal(self, key: "tuple[str, str]") -> None:
        if self.sheets is None:
            return
        if QtWidgets.QMessageBox.question(
                self, "Group table", f"Remove {key[0]} ({key[1]}) from {self.table_name()}?"
        ) != QtWidgets.QMessageBox.StandardButton.Yes:
            return
        gd.remove_recording(self.sheets, key[0], key[1])
        self.animals = gd.animals_frame(self.sheets)
        self.persist(f"{key[0]} removed")
        self._summary()
        QtCore.QTimer.singleShot(0, self._refresh_animals)
        self._fill_choices()
        self.changed()

    def add_open(self) -> None:
        """Tk _add_open: the recording open written to the table (created if new)."""
        from ecg.app.group_helpers import add_open_recording_to_group_table
        host = self.win.figures
        comparison = self.win.recording.analysis.last_comparison
        if self.sheets is not None and not self.path:
            try:
                n, replaced, what = add_open_recording_to_group_table(
                    host, "", comparison=comparison, sheets=self.sheets)
            except Exception as exc:
                QtWidgets.QMessageBox.critical(self, "Group table", str(exc))
                return
            self.show_sheets(self.sheets)
            self.say(f"✓  {what} — {'updated in' if replaced else 'added to'} "
                     f"{self.table_name()} ({n} animals)")
            return
        path = self.path if self.sheets is not None else ""
        if not path:
            path, _f = QtWidgets.QFileDialog.getSaveFileName(
                self, "Group table: add the recording open (created if new)",
                "group_table.xlsx", "Excel workbook (*.xlsx);;All files (*)",
                options=QtWidgets.QFileDialog.Option.DontConfirmOverwrite)
            if not path:
                return
        try:
            n, replaced, what = add_open_recording_to_group_table(
                host, path, comparison=comparison)
        except Exception as exc:
            QtWidgets.QMessageBox.critical(self, "Group table", str(exc))
            return
        if self.load(path):
            self.say(f"✓  {what} — {'updated in' if replaced else 'added to'} "
                     f"{os.path.basename(path)} ({n} animals)")

    def save_as(self) -> None:
        if self.sheets is None:
            return
        path, _f = QtWidgets.QFileDialog.getSaveFileName(
            self, "Save the group table as",
            self.path or "group_table.xlsx", "Excel workbook (*.xlsx);;All files (*)")
        if not path:
            return
        try:
            gd.write_sheets(path, self.sheets)
        except Exception as exc:
            QtWidgets.QMessageBox.critical(self, "Group table", str(exc))
            return
        self.path = path
        self._summary()
        self.buttons["reload"].setEnabled(True)
        self.say(f"✓  Saved as {os.path.basename(path)}")

    def close_table(self) -> None:
        if self.sheets is None:
            return
        if not self.path and QtWidgets.QMessageBox.question(
                self, "Group table", f"Close {self.table_name()}? It was never saved as Excel."
        ) != QtWidgets.QMessageBox.StandardButton.Yes:
            return
        self.path = ""
        self.show_sheets(None)
        self.say("")

    # ── analyses ────────────────────────────────────────────
    def _set_items(self, cb: QtWidgets.QComboBox, items: "list[str]", current: str) -> None:
        cb.blockSignals(True)
        cb.clear()
        cb.addItems(items)
        if current in items:
            cb.setCurrentText(current)
        cb.blockSignals(False)

    def _fill_choices(self) -> None:
        sheets = self.sheets or {}
        seg = sheets.get(gd.SHEET_SEGMENTS)
        tags = gc.segment_tags(seg) if seg is not None and len(seg) else []
        a = self.cb_a.currentText() if self.cb_a.currentText() in tags else (tags[0] if tags
                                                                              else "")
        b = self.cb_b.currentText()
        if b not in tags or b == a:
            b = next((t for t in tags if t != a), a)
        self._set_items(self.cb_a, tags, a)
        self._set_items(self.cb_b, tags, b)
        labels = gd.annotation_labels(sheets.get(gd.SHEET_ANNOT))
        stim = self.cb_stim.currentText()
        self._set_items(self.cb_stim, labels, stim if stim in labels else
                        (labels[0] if labels else ""))
        evs = [ALL_EVENTS] + gc.event_labels(sheets)
        self._set_items(self.cb_ev, evs, self.cb_ev.currentText() or ALL_EVENTS)
        cfgs = gc.event_configs(sheets)
        self._set_items(self.cb_cfg, cfgs, self.cb_cfg.currentText() if
                        self.cb_cfg.currentText() in cfgs else (cfgs[0] if cfgs else ""))

    def _analysis_changed(self, index: int) -> None:
        # One "All metrics" for every analysis (Tk's st["all"]).
        on = self._all_value()
        self.opts.setCurrentIndex(index)
        for c in self._all_checks:
            c.blockSignals(True)
            c.setChecked(on)
            c.blockSignals(False)
        self.changed()

    def _all_value(self) -> bool:
        return getattr(self, "_all", False)

    def _read_all(self) -> None:
        src = {gc.AN_SEGMENTS: self.chk_all_seg, gc.AN_WHOLE: self.chk_all_wh,
               gc.AN_EVENTS: self.chk_all_ev}.get(self.cb_an.currentText())
        if src is not None:
            self._all = src.isChecked()

    def run(self) -> "Optional[gc.GroupResult]":
        """Tk _run."""
        from ecg.app.group_helpers import _bin_size, _float
        sheets, an = self.sheets, self.animals
        if sheets is None or an is None:
            return None
        mode, by = self.cb_an.currentText(), self.cb_by.currentText()
        metrics = "all" if self._all_value() else None
        pct = self.chk_pct.isEnabled() and self.chk_pct.isChecked()
        if by == gcond.BY_CONDITION:
            if mode == gc.AN_SEGMENTS:
                return gcond.analyse_segments_by_condition(
                    sheets, an, self.cb_a.currentText(), self.cb_b.currentText(), metrics,
                    pairs=self.cb_pairs.currentText(), leave_out=self.chk_leave.isChecked(),
                    pct=pct)
            if mode == gc.AN_WHOLE:
                return gcond.analyse_whole_by_condition(sheets, an, metrics)
            raise ValueError("By Condition works on Pre/Post segments and Whole recording "
                             "(not yet on the time course or the event-locked results).")
        if mode == gc.AN_SEGMENTS:
            return gc.analyse_segments(sheets, an, by, self.cb_a.currentText(),
                                       self.cb_b.currentText(), metrics,
                                       pairs=self.cb_pairs.currentText(),
                                       leave_out=self.chk_leave.isChecked(), pct=pct)
        if mode == gc.AN_WHOLE:
            return gc.analyse_whole(sheets, an, by, metrics)
        if mode == gc.AN_EVENTS:
            ev = "" if self.cb_ev.currentText() == ALL_EVENTS else self.cb_ev.currentText()
            return gc.analyse_events(sheets, an, by, ev, metrics,
                                     config=self.cb_cfg.currentText() or None)
        stim = self.cb_stim.currentText()
        if not stim:
            annot = sheets.get(gd.SHEET_ANNOT)
            if gd.annotation_labels(annot):
                raise ValueError("Choose the Time 0 annotation (the stimulation) to align "
                                 "the time course on.")
            if annot is not None and len(annot):
                raise ValueError("Choose the Time 0 annotation: those of the table have no "
                                 "name. Name the stimulation in each recording, then Add "
                                 "open recording.")
            raise ValueError("No annotation in the table to align on: annotate the "
                             "stimulation in each recording, then Add open recording.")
        e = {k: _Text(v) for k, v in self.ed.items()}
        return gc.analyse_time(
            sheets, an, by, stim, self.cb_tcm.currentText(),
            bin_s=_bin_size(e["bin"]), start_min=_float(e["from"], -10.0),
            end_min=_float(e["to"], 30.0),
            window_min=(_float(e["w0"], 0.0), _float(e["w1"], 5.0)),
            delta=self.chk_delta.isChecked())

    def changed(self, keep_msg: bool = False) -> None:
        self._read_all()
        pairs = self.cb_pairs.currentText()
        ref_mode = pairs == gc.PAIRS_REF
        self.cb_a.setEnabled(pairs != gc.PAIRS_ALL)
        self.cb_b.setEnabled(pairs == gc.PAIRS_ONE)
        self.lbl_cmp.setText("Reference" if ref_mode else "Compare")
        self.lbl_vs.setEnabled(pairs == gc.PAIRS_ONE)
        self.chk_pct.setEnabled(ref_mode or (self.cb_by.currentText() == gcond.BY_CONDITION
                                             and pairs == gc.PAIRS_ONE))
        if not keep_msg:
            self.say("")
        self.lbl_out.configure(text="")
        if self.sheets is None:
            self.res = None
            self.show_result(None, "Open a group table")
            return
        try:
            res = self.run()
        except Exception as exc:
            self.res = None
            self.show_result(None, str(exc))
            return
        self.res = res
        self.show_result(res)

    def show_result(self, res: "Optional[gc.GroupResult]", error: str = "") -> None:
        for b in (self.btn_stats, self.btn_fig, self.btn_prism):
            b.setEnabled(res is not None)
        t = self.tbl_res
        t.clear()
        if res is None:
            # No table, the reason in the notes line: a one-column header
            # held the message, cut to its first letters.
            t.setRowCount(0)
            t.setColumnCount(0)
            t.setVisible(False)
            self.lbl_notes.setText(error or "No result")
            self.cb_fm.setVisible(False)
            msg = error or "No result"
            # The empty state of the figures (a faint chart, the sentence, and
            # Open Excel… while no table is open).
            self.slot.set_placeholder(msg)
            self.slot.set_placeholder_action("Open Excel…", self.open_dialog
                                             if msg == "Open a group table" else None)
            self.slot.clear()
            return
        d = res.display
        cols = [c for c in d.columns if not str(c).startswith("_")]
        t.setColumnCount(len(cols))
        t.setHorizontalHeaderLabels([str(c) for c in cols])
        t.setRowCount(0)
        bold = QtGui.QFont()
        bold.setBold(True)
        sig_color = QtGui.QColor("#2E7D32")
        for head, rows in gc.display_by_family(d):
            if head:
                r = t.rowCount()
                t.insertRow(r)
                item = QtWidgets.QTableWidgetItem(head.upper())
                item.setFont(bold)
                t.setItem(r, 0, item)
                t.setSpan(r, 0, 1, len(cols))
            for _, row in rows.iterrows():
                r = t.rowCount()
                t.insertRow(r)
                p = row.get("_p")
                sig = isinstance(p, float) and math.isfinite(p) and p < 0.05
                for c, col in enumerate(cols):
                    item = QtWidgets.QTableWidgetItem(str(row[col]))
                    if sig:
                        item.setForeground(sig_color)
                    t.setItem(r, c, item)
        t.resizeColumnsToContents()
        t.setVisible(True)
        fit_table_height(t, max_px=460)
        self.lbl_notes.setText("\n".join(f"⚠  {n}" for n in res.notes))
        self._fig_choices(res)
        self.draw()

    def _fig_choices(self, res: "gc.GroupResult") -> None:
        """The view choice (shown when the result can show every segment)
        and the metric list of the figure shown."""
        from ecg.app.group_tab_figure import figure_data
        has_all = self._with_all_segments(res)
        self._has_all = has_all
        self.cb_fig_view.setVisible(has_all)
        data_f = figure_data(res, self.fig_all and has_all)
        fm: "list[str]" = []
        if data_f.get("kind") in ("paired", "dots", "segments"):
            fm = list(data_f.get("values", {})) + list(data_f.get("poincare") or {})
        self.cb_fm.blockSignals(True)
        current = self.cb_fm.currentText()
        self.cb_fm.clear()
        self.cb_fm.addItems(fm)
        if fm:
            self.cb_fm.setCurrentText(current if current in fm else self._first_metric(fm))
        self.cb_fm.blockSignals(False)
        self.cb_fm.setVisible(bool(fm))

    def _segment_count(self) -> int:
        seg = (self.sheets or {}).get(gd.SHEET_SEGMENTS)
        try:
            return len(gc.segment_tags(seg)) if seg is not None and len(seg) else 0
        except Exception:
            return 0

    def _with_all_segments(self, res: "gc.GroupResult") -> bool:
        """Whether the figure can show every segment at once (Pre/Post
        segments tested by pair, the table holding 3 segments or more). Its
        figure (that of All vs reference, the tests left aside) is made the
        first time that view is shown, then kept with *res*."""
        if res.figure.get("all_segments"):
            return True
        pairs = self.cb_pairs.currentText()
        if (self.cb_an.currentText() != gc.AN_SEGMENTS or pairs == gc.PAIRS_REF
                or res.figure.get("kind") not in ("paired", "segments")
                or self._segment_count() < 3):
            return False
        if not self.fig_all:
            return True                          # made when chosen
        sheets, an = self.sheets, self.animals
        tags = gc.segment_tags(sheets.get(gd.SHEET_SEGMENTS))
        ref = self.cb_a.currentText() if self.cb_a.currentText() in tags else tags[0]
        metrics = "all" if self._all_value() else None
        try:
            if self.cb_by.currentText() == gcond.BY_CONDITION:
                whole = gcond.analyse_segments_by_condition(
                    sheets, an, ref, "", metrics, pairs=gc.PAIRS_REF,
                    leave_out=self.chk_leave.isChecked())
            else:
                whole = gc.analyse_segments_vs_reference(
                    sheets, an, self.cb_by.currentText(), ref, metrics,
                    leave_out=self.chk_leave.isChecked())
        except Exception as exc:
            log.debug("all-segments figure not made: %s", exc)
            return False
        if whole.figure.get("kind") != "segments":
            return False
        res.figure["all_segments"] = whole.figure
        return True

    def _fig_view(self, view: str) -> None:
        from ecg.app.group_helpers import FIG_ALL_SEGMENTS
        self.fig_all = view == FIG_ALL_SEGMENTS
        if self.res is None:
            return
        self._fig_choices(self.res)
        self.draw()

    @staticmethod
    def _first_metric(names: "list[str]") -> str:
        """FamilyCombo.first: the first metric of the first family."""
        from ecg.core.metric_families import by_family, family_of
        groups = by_family(names, family_of)
        return next((ns[0] for _f, ns in groups if ns), names[0])

    def _fig_metric(self) -> "Optional[str]":
        return (self.cb_fm.currentText() or None) if self.cb_fm.count() else None

    def draw(self) -> None:
        res = self.res
        if res is None:
            return
        from ecg.app.group_tab_figure import draw_group_tab_figure
        metric, lines = self._fig_metric(), self.chk_lines.isChecked()
        all_seg = self.fig_all and getattr(self, "_has_all", False)
        self.slot.update(lambda fig: draw_group_tab_figure(fig, res, metric=metric,
                                                           show_animals=lines,
                                                           all_segments=all_seg))

    # ── exports ─────────────────────────────────────────────
    def _base(self) -> str:
        return os.path.splitext(os.path.basename(self.path or "group"))[0]

    def save_stats(self) -> None:
        from ecg.app.group_helpers import _file_tag
        res = self.res
        if res is None:
            return
        path, _f = QtWidgets.QFileDialog.getSaveFileName(
            self, "Save the group statistics",
            os.path.join(os.path.dirname(self.path),
                         f"{self._base()}_{_file_tag(res.analysis)}_stats.xlsx"),
            "Excel workbook (*.xlsx);;All files (*)")
        if not path:
            return
        try:
            gc.write_results(path, res, os.path.basename(self.path))
        except Exception as exc:
            QtWidgets.QMessageBox.critical(self, "Group statistics", str(exc))
            return
        self.lbl_out.configure(text=f"✓  statistics → {os.path.basename(path)}")

    def save_figure(self) -> None:
        from matplotlib.figure import Figure
        from ecg.app.group_tab_figure import draw_group_tab_figure
        from ecg.app.group_helpers import _file_tag
        from ecg.app.theme import publication_style
        res = self.res
        if res is None:
            return
        path, _f = QtWidgets.QFileDialog.getSaveFileName(
            self, "Save the group figure",
            os.path.join(os.path.dirname(self.path),
                         f"{self._base()}_{_file_tag(res.analysis)}.png"),
            "PNG image (300 dpi) (*.png);;PDF (vector) (*.pdf);;SVG (vector) (*.svg)")
        if not path:
            return
        fig = Figure(figsize=FIG_SIZE, dpi=300, facecolor="white", layout="constrained")
        try:
            with publication_style():          # on white whatever the theme on screen
                draw_group_tab_figure(fig, res, metric=self._fig_metric(),
                                      show_animals=self.chk_lines.isChecked(),
                                      all_segments=self.fig_all
                                      and getattr(self, "_has_all", False))
                fig.savefig(path, dpi=300, facecolor="white", bbox_inches="tight")
        except Exception as exc:
            QtWidgets.QMessageBox.critical(self, "Group figure", str(exc))
            return
        finally:
            import matplotlib.pyplot as plt
            plt.close(fig)
        self.lbl_out.configure(text=f"✓  figure → {os.path.basename(path)}")

    def _notes(self, res: "gc.GroupResult") -> "list[tuple[str, Any]]":
        from ecg.io.prism_template import grouped_notes
        return ([("Group table", os.path.basename(self.path))] + list(res.settings)
                + [("Groups", ", ".join(f"{g}" for g in res.groups)),
                   ("Animals", res.n_animals)] + [("Note", n) for n in res.notes]
                + grouped_notes(res.prism))

    def prism_new(self, path: "Optional[str]" = None) -> None:
        from ecg.io.prism_template import write_metric_pzfx
        from ecg.app.group_helpers import _file_tag
        res = self.res
        if res is None:
            return
        if path is None:
            path, _f = QtWidgets.QFileDialog.getSaveFileName(
                self, "Export to GraphPad Prism",
                os.path.join(os.path.dirname(self.path),
                             f"{self._base()}_{_file_tag(res.analysis)}.pzfx"),
                "GraphPad Prism (*.pzfx);;All files (*)")
        if not path:
            return
        try:
            n = write_metric_pzfx(res.prism, path, notes=self._notes(res))
        except Exception as exc:
            log.exception("group tab Prism export")
            QtWidgets.QMessageBox.critical(self, "Prism export", str(exc))
            return
        self.lbl_out.configure(text=f"✓  Prism: {n} tables → {os.path.basename(path)}")

    def prism_fill(self, template: "Optional[str]" = None, out: "Optional[str]" = None) -> None:
        from ecg.io.prism_template import PrismTemplateError, fill_template
        res = self.res
        if res is None:
            return
        cmp_tab = self.win.compare                  # the template asked as there
        tpl = template or cmp_tab.ask_prism_template()
        if not tpl:
            return
        out = out or cmp_tab.ask_filled_path(tpl, self._base())
        if not out:
            return
        try:
            report = fill_template(tpl, res.prism, out,
                                   notes=self._notes(res) + [("Prism template",
                                                              os.path.basename(tpl))])
        except Exception as exc:
            if not isinstance(exc, PrismTemplateError):
                log.exception("group tab Prism template")
            QtWidgets.QMessageBox.critical(self, "Prism template", str(exc))
            return
        self.lbl_out.configure(
            text=(("⚠  " if report.warn else "✓  ") + f"Prism template {os.path.basename(tpl)}: "
                  f"{report.summary()} → {os.path.basename(out)}"),
            text_color="#E65100" if report.warn else None)
