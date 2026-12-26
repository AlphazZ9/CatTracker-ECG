# -*- coding: utf-8 -*-
"""
ecg.qt.main_window
------------------
The main window: a header (file, Open, theme, progress and Cancel), the
eight tabs of the Tk interface in the same order, and a status bar.

It owns the Recording (ecg.core.recording) the tabs read and write, and
runs their background jobs (ecg.qt.workers): a job's result lands only if
the recording is still the one it started on (the "generation" guard of
the Tk interface), and Cancel stops the running jobs at their next
progress checkpoint.
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import Any, Callable, Optional

from PySide6 import QtCore, QtGui, QtWidgets

import ecg
from ecg.core.analysis import analyse_hrv_freq, analyse_hrv_nonlinear
from ecg.core.recording import Recording
from ecg.qt import theme
from ecg.qt.figure_host import FigureHost, sync_figure_theme
from ecg.qt.tabs.detection_tab import DetectionTab
from ecg.qt.tabs.events_tab import EventsTab
from ecg.qt.tabs.report_tab import ReportTab
from ecg.qt.tabs.morphology_tab import MorphologyTab
from ecg.qt.tabs.time_course_tab import TimeCourseTab
from ecg.qt.tabs.rhythm_tab import RhythmTab
from ecg.qt.tabs.compare_tab import CompareTab
from ecg.qt.tabs.group_tab import GroupTab
from ecg.qt.tabs.breathing_tab import STALE as BREATHING_STALE, BreathingTab
from ecg.qt.workers import Job, JobRunner
from ecg.services.analysis_service import run_core_analysis
from ecg.app.tab_keys import (TAB_BREATHING, TAB_COMPARE, TAB_DETECTION, TAB_GROUP, TAB_EVENTS, TAB_HRV, TAB_MORPHOLOGY, TAB_ORDER,
                             TAB_REPORT,
                             TAB_TIME_COURSE, TIME_COURSE_MODES)

FILE_FILTER = "Recordings (*.mat *.smr);;All files (*)"
# The keyboard shortcuts (F1): (keys, what they do).
SHORTCUTS = (
    ("Ctrl+K", "Search commands and pages"),
    ("Ctrl+D", "Detect peaks"),
    ("Ctrl+R", "Analyze"),
    ("Ctrl+O", "Open a recording"),
    ("Ctrl+S", "Save session"),
    ("Ctrl+E", "Export Excel"),
    ("Ctrl+Shift+E", "Export RR intervals CSV"),
    ("Ctrl+M", "Compare segments"),
    ("Ctrl+Z / Ctrl+Y", "Undo / redo peak edits"),
    ("← / →", "Move the ECG view (Signal); the previous / next flagged breath (Breathing)"),
    ("[ / ]", "The previous / next flagged beat, centred (Signal)"),
    ("Delete", "Exclude or restore the peak at the centre of the view (Signal)"),
    ("Insert or +", "Add a peak at the centre of the view (Signal)"),
    ("A", "Add the possible breath (Breathing)"),
    ("Tab / Shift+Tab", "Move between the controls (a ring shows where)"),
    ("F1", "This help"),
)
SHORTCUTS_TEXT = "".join(f"{k:<16}{v}\n" for k, v in SHORTCUTS)


def shortcuts_html() -> str:
    """The shortcuts as a two-column table (the plain text was aligned with
    spaces, which only held in a fixed-width font)."""
    from html import escape
    rows = "".join(f"<tr><td style='padding:2px 16px 2px 0'><b>{escape(k)}</b></td>"
                   f"<td style='padding:2px 0'>{escape(v)}</td></tr>" for k, v in SHORTCUTS)
    return f"<table cellspacing='0'>{rows}</table>"


log = logging.getLogger("ecg")

class _TabSwitcher:
    """app.tabs.set(name) / .get() of the Tk interface, on the Qt tab widget."""

    def __init__(self, tabs: QtWidgets.QTabWidget,
                 held: "Optional[Callable[[], bool]]" = None) -> None:
        self._tabs = tabs
        # While Analyze all runs, a result landing does not change the tab
        # shown (the user stays where they are).
        self._held = held or (lambda: False)

    def set(self, name: str) -> None:
        if self._held():
            return
        for i in range(self._tabs.count()):
            if self._tabs.tabText(i).replace("&&", "&") == name:
                self._tabs.setCurrentIndex(i)

    def get(self) -> str:
        return self._tabs.tabText(self._tabs.currentIndex()).replace("&&", "&")


def status_short(text: str, limit: int = 90) -> str:
    """*text* for the status bar: whole when short, else up to its first
    explanation (" (", ": " or " — " past 12 characters), else cut at a word
    with an ellipsis."""
    text = " ".join((text or "").split())
    if len(text) <= limit:
        return text
    for sep in (" (", ": ", " — ", "; "):
        i = text.find(sep, 12)
        if 0 < i <= limit:
            return text[:i] + "…"
    cut = text.rfind(" ", 0, limit)
    return text[:cut if cut > 12 else limit] + "…"


class MainWindow(QtWidgets.QMainWindow):
    recording_changed = QtCore.Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(f"ECG Analysis {ecg.__version__}")
        self.resize(1400, 860)
        self.setMinimumSize(1100, 640)
        self.recording = Recording()
        self.session_dirty = False
        self.generation = 0
        self.peaks_version = 0          # +1 each time the peaks change (peaks_changed)
        self.jobs = JobRunner(self)
        self._active: "list[tuple[Job, str]]" = []     # the jobs running, oldest first
        from ecg.qt.errors import ErrorReporter
        self.errors = ErrorReporter(self)
        self.figures = FigureHost(self)          # the shared figure code's "app"

        central = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(central)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self._build_header())
        # No context line under the header (the Tk context strip): each tab's
        # dot says whether its results are up to date, and why not in its
        # tooltip; the Signal page shows the window and the peaks, the
        # Report the RR bounds, exclusions and artifact correction.
        # A ring on the widget Tab moved to (not on clicks): WCAG 2.4.7.
        from ecg.qt.widgets.focus_ring import FocusRing
        self.focus_ring = FocusRing(self)
        # A running computation in sight, over the page: what runs, how far,
        # for how long, and Cancel (the status bar's corner went unseen).
        self.busy_band = self._build_busy_band()
        lay.addWidget(self.busy_band)
        body = QtWidgets.QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        lay.addLayout(body, 1)
        # The pages are tabs along the top, as in the Tk interface, each with
        # its state dot (up to date / out of date / not computed).
        self.tabs = QtWidgets.QTabWidget(objectName="MainTabs")
        self.tabs.setDocumentMode(True)
        self.tabs.tabBar().setExpanding(False)
        self.tabs.tabBar().setDrawBase(False)
        self.tabs.tabBar().setUsesScrollButtons(False)
        self.tab_widgets: "dict[str, QtWidgets.QWidget]" = {}
        for name in TAB_ORDER:
            if name == TAB_DETECTION:
                w = DetectionTab(self)
            elif name == TAB_HRV:
                w = RhythmTab(self)
            elif name == TAB_MORPHOLOGY:
                w = MorphologyTab(self)
            elif name == TAB_TIME_COURSE:
                w = TimeCourseTab(self)
            elif name == TAB_EVENTS:
                w = EventsTab(self)
            elif name == TAB_BREATHING:
                w = BreathingTab(self)
            elif name == TAB_GROUP:
                w = GroupTab(self)
            elif name == TAB_COMPARE:
                w = CompareTab(self)
            elif name == TAB_REPORT:
                w = ReportTab(self)
            else:
                raise ValueError(f"no tab named {name!r}")
            self.tab_widgets[name] = w
            self.tabs.addTab(w, name.replace("&", "&&"))   # "&" alone marks a shortcut
        self.sidebar = self._build_sidebar()        # kept for its state dots, not shown
        self.sidebar.hide()
        body.addWidget(self.tabs, 1)
        self._legend = self._build_tab_legend()
        # Over the right end of the tab bar, centred on its line by
        # _fit_tab_legend (as a corner widget Qt set it ~10 px under the names).
        self._legend.setParent(self.tabs)
        self._legend.hide()                         # shown once it fits (_fit_tab_legend)
        self.setCentralWidget(central)
        self.setStatusBar(QtWidgets.QStatusBar())
        self.statusBar().setSizeGripEnabled(False)
        from ecg.qt.widgets.shell import Toast
        self.toast = Toast(self)
        self.detection: DetectionTab = self.tab_widgets[TAB_DETECTION]   # type: ignore[assignment]
        self.rhythm: RhythmTab = self.tab_widgets[TAB_HRV]                # type: ignore[assignment]
        self.morphology: MorphologyTab = self.tab_widgets[TAB_MORPHOLOGY]  # type: ignore[assignment]
        self.time_course: TimeCourseTab = self.tab_widgets[TAB_TIME_COURSE]  # type: ignore[assignment]
        self.events: EventsTab = self.tab_widgets[TAB_EVENTS]  # type: ignore[assignment]
        self.report: ReportTab = self.tab_widgets[TAB_REPORT]  # type: ignore[assignment]
        self.compare: CompareTab = self.tab_widgets[TAB_COMPARE]  # type: ignore[assignment]
        self.group: GroupTab = self.tab_widgets[TAB_GROUP]  # type: ignore[assignment]
        self.breathing: BreathingTab = self.tab_widgets[TAB_BREATHING]  # type: ignore[assignment]
        # The exports read the Breathing tab: its state (Report line, Include)
        # and its view, the ZIP's 10_breathing_experimental figure.
        self.figures._breathing_state = self.breathing.state
        self.figures._breathing_view = self.breathing.zip_view()
        from ecg.qt.dialogs.settings_dialog import SettingsDialog
        from ecg.qt.session import QtSession
        self.settings = SettingsDialog(self)
        self.detection.link_settings(self.settings)
        from ecg.qt.dialogs.recording_dialog import RecordingDialog
        self.recording_sheet = RecordingDialog(self)
        self.session = QtSession(self)
        self.tabs.currentChanged.connect(self._page_changed)
        self.sidebar.select(TAB_DETECTION)
        self.tabs.currentChanged.connect(
            lambda i: self.report.refresh() if self.tabs.widget(i) is self.report else None)
        self.tabs.currentChanged.connect(       # the group table may have changed
            lambda i: self.compare.group_refresh() if self.tabs.widget(i) is self.compare
            else None)
        # What the Tk controllers call to show a tab / a Time course mode.
        self.figures.tabs = _TabSwitcher(self.tabs, held=self.analyze_all_running)
        self.figures._show_time_mode = lambda mode: self.time_course.setCurrentIndex(
            TIME_COURSE_MODES.index(mode) if mode in TIME_COURSE_MODES else 0)

        self._build_menu()
        self._build_header_menus()
        # The out-of-date banners follow the state on a tick, as Tk's shell
        # tick: only the tab shown is looked at (cheap: freshness.status).
        self._tab_state_shown: "dict[str, tuple]" = {}
        self._banner_timer = QtCore.QTimer(self, interval=1000)
        self._banner_timer.timeout.connect(self.refresh_banners)
        self._banner_timer.start()
        self.tabs.currentChanged.connect(lambda _i: self.refresh_banners())
        QtGui.QShortcut(QtGui.QKeySequence.StandardKey.Undo, self,
                        activated=lambda: self._shortcut_edit(redo=False))
        QtGui.QShortcut(QtGui.QKeySequence("Ctrl+Y"), self,
                        activated=lambda: self._shortcut_edit(redo=True))
        # The Tk interface's shortcuts (Help > Keyboard shortcuts).
        # Detect peaks is Ctrl+D, not Space: a stray Space press re-detected
        # and replaced the peaks edited by hand.
        for key, fn in (("Ctrl+K", self.open_palette),
                        ("Ctrl+D", self._shortcut_detect), ("Ctrl+R", self._shortcut_analyze),
                        ("Ctrl+E", lambda: self.figures.export_ctrl.export_excel()),
                        ("Ctrl+Shift+E", lambda: self.figures.export_ctrl.export_rr_csv()),
                        ("Ctrl+M", lambda: self.tabs.setCurrentWidget(self.compare)),
                        ("Left", lambda: self._shortcut_pan(-1)),
                        ("Right", lambda: self._shortcut_pan(+1)),
                        ("PgUp", lambda: self._shortcut_page(-1)),
                        ("PgDown", lambda: self._shortcut_page(+1)),
                        # Peak review and editing without the mouse (Signal).
                        ("[", lambda: self._shortcut_signal(lambda d: d.step_spike(-1))),
                        ("]", lambda: self._shortcut_signal(lambda d: d.step_spike(+1))),
                        ("Delete", lambda: self._shortcut_signal(lambda d: d.key_edit("left"))),
                        ("Backspace",
                         lambda: self._shortcut_signal(lambda d: d.key_edit("left"))),
                        ("Insert", lambda: self._shortcut_signal(lambda d: d.key_edit("right"))),
                        ("+", lambda: self._shortcut_signal(lambda d: d.key_edit("right")))):
            QtGui.QShortcut(QtGui.QKeySequence(key), self, activated=fn)
        self.apply_shell_palette(theme.current())
        self.refresh_primary()

    # ── layout ──────────────────────────────────────────────
    def _build_menu(self) -> None:
        """No menu bar (more room for the charts): its commands are in the
        header -- Open, ▾ recent, Save session, Export, More -- and in the
        command search (Ctrl+K); its shortcuts stay."""
        self.menuBar().hide()
        # The recent files, filled when shown (also the header's ▾ menu).
        self.menu_recent = QtWidgets.QMenu(self)
        self.menu_recent.aboutToShow.connect(self._fill_recent_menu)
        for key, fn in ((QtGui.QKeySequence.StandardKey.Open, self.open_dialog),
                        (QtGui.QKeySequence.StandardKey.Save, lambda: self.session.save()),
                        (QtGui.QKeySequence.StandardKey.Quit, self.close),
                        (QtGui.QKeySequence("F1"), self.show_shortcuts)):
            QtGui.QShortcut(QtGui.QKeySequence(key), self, activated=fn)

    def show_about(self) -> None:
        QtWidgets.QMessageBox.about(
            self, "ECG Analysis", f"ECG Analysis {ecg.__version__}\nQt interface (PySide6).")

    def _fill_recent_menu(self) -> None:
        """The last files opened (newest first), then the registry view."""
        import os
        m = self.menu_recent
        m.clear()
        paths = [p for p in self.figures.session.recent_files if os.path.exists(p)]
        if not paths:
            from ecg.qt.dialogs.recent_dialog import recent_rows
            paths = [r["filepath"] for r in recent_rows([])][:8]
        if not paths:
            m.addAction("No recent files yet").setEnabled(False)
        for p in paths:
            act = m.addAction(Path(p).name)
            act.setToolTip(p)
            act.triggered.connect(lambda _c=False, p=p: self.open_recent_path(p))
        m.addSeparator()
        act = m.addAction("Change channel…")
        act.setToolTip("Load another channel of the open file")
        act.setEnabled(bool(self.recording.signal.filepath))
        act.triggered.connect(lambda _c=False: self.change_channel())
        m.addAction("All recent recordings (stats, cohort trends)…").triggered.connect(
            self.open_recent)

    def open_recent(self) -> None:
        from ecg.qt.dialogs.recent_dialog import RecentDialog
        self.recent_dialog = RecentDialog(self)
        self.recent_dialog.show()

    def open_log_folder(self) -> None:
        from ecg.qt.errors import default_log_dir
        d = default_log_dir()
        d.mkdir(parents=True, exist_ok=True)
        QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(str(d)))

    def _build_header(self) -> QtWidgets.QFrame:
        """The app's mark, the recording (a chip: click for its subject,
        project and notes), whether it is saved, and one primary button that
        follows the step: Open, then Detect peaks, then Analyze."""
        from ecg.qt.widgets.shell import ClickableFrame
        bar = QtWidgets.QFrame(objectName="Header")
        bar.setFixedHeight(54)
        row = QtWidgets.QHBoxLayout(bar)
        row.setContentsMargins(16, 0, 16, 0)
        row.setSpacing(10)
        self.lbl_logo = QtWidgets.QLabel()
        row.addWidget(self.lbl_logo)
        title = QtWidgets.QLabel("ECG Analysis")
        title.setStyleSheet("font-weight: 600;")
        row.addWidget(title)
        version = self.lbl_version = QtWidgets.QLabel(ecg.__version__)
        version.setProperty("muted", True)
        version.setToolTip(f"ECG Analysis {ecg.__version__}")
        version.setMinimumWidth(60)
        row.addWidget(version)
        self.chip_file = ClickableFrame(objectName="Chip")
        self.chip_file.setFixedHeight(34)
        self.chip_file.setToolTip("Subject ID, sex, project and notes of this recording")
        self.chip_file.clicked.connect(self._file_chip_clicked)
        chip = QtWidgets.QHBoxLayout(self.chip_file)
        chip.setContentsMargins(12, 6, 10, 6)
        chip.setSpacing(8)
        # Cut with "…" when the header is short of room: the file name first,
        # the whole text in the tooltip.
        from ecg.qt.widgets.shell import ElidedLabel
        self.lbl_file = ElidedLabel("No recording", mode=QtCore.Qt.TextElideMode.ElideRight)
        self.lbl_file.setStyleSheet("font-weight: 600;")
        chip.addWidget(self.lbl_file)
        self.lbl_chip_arrow = QtWidgets.QLabel()
        chip.addWidget(self.lbl_chip_arrow)
        row.addWidget(self.chip_file)
        # The recording's experiment (ecg.app.experiment_controller): asked
        # at open, kept by the session; click to change it.
        self.btn_experiment = QtWidgets.QToolButton()
        self.btn_experiment.setAutoRaise(True)
        self.btn_experiment.setToolTip("The experiment of this recording (click to change). "
                                       "The Group tab builds a group from an experiment's "
                                       "saved sessions.")
        self.btn_experiment.clicked.connect(self.ask_experiment)
        self.btn_experiment.hide()
        row.addWidget(self.btn_experiment)
        row.addStretch(1)
        # The actions of the Tk header, in its order: Open (and its recent
        # files), Detect peaks, Analyze all, Save session, Export…, Undo,
        # Redo and the More menu.
        self.lbl_saved = QtWidgets.QLabel("")
        self.lbl_saved.setProperty("muted", True)
        row.addWidget(self.lbl_saved)
        self.btn_open = QtWidgets.QPushButton("Open")
        self.btn_open.setToolTip("Open a recording (Ctrl+O)")
        self.btn_open.clicked.connect(self.open_dialog)
        row.addWidget(self.btn_open)
        self.btn_recent = QtWidgets.QToolButton()
        # Named as the other menus ("Recent ▾"): a lone 18 px "▾" against
        # Open was a small target, easily missed.
        self.btn_recent.setText("Recent")
        self.btn_recent.setToolTip("Recent recordings")
        self.btn_recent.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        row.addWidget(self.btn_recent)
        self.btn_detect_top = QtWidgets.QPushButton("Detect peaks")
        self.btn_detect_top.setToolTip("Find the R peaks with the method and threshold of the "
                                       "detection bar (Ctrl+D)")
        self.btn_detect_top.clicked.connect(lambda: self.detection.detect())
        row.addWidget(self.btn_detect_top)
        self.btn_analyze = QtWidgets.QPushButton("Analyze all")
        self.btn_analyze.setProperty("primary", True)
        self.btn_analyze.clicked.connect(self.analyze_all)
        row.addWidget(self.btn_analyze)
        self.btn_save = QtWidgets.QPushButton("Save session")
        self.btn_save.setToolTip("Save the peaks, edits, results and settings of this recording; "
                                 "they are offered again when the file is reopened (Ctrl+S)")
        self.btn_save.setEnabled(False)
        self.btn_save.clicked.connect(lambda: self.session.save())
        row.addWidget(self.btn_save)
        self.btn_export = QtWidgets.QToolButton()
        self.btn_export.setText("Export")
        self.btn_export.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        row.addWidget(self.btn_export)
        self.btn_undo_top = QtWidgets.QPushButton("↶ Undo")
        self.btn_undo_top.setToolTip("Undo the last peak edit (Ctrl+Z)")
        self.btn_undo_top.clicked.connect(lambda: self.detection.undo())
        row.addWidget(self.btn_undo_top)
        self.btn_redo_top = QtWidgets.QPushButton("↷ Redo")
        self.btn_redo_top.setToolTip("Redo (Ctrl+Y)")
        self.btn_redo_top.clicked.connect(lambda: self.detection.redo())
        row.addWidget(self.btn_redo_top)
        # Settings in sight (channel, filters, RR bounds): it was only in More.
        self.btn_settings_top = QtWidgets.QPushButton("Settings")
        self.btn_settings_top.setToolTip("Settings… (channel, rate, filters, RR bounds)")
        self.btn_settings_top.setAccessibleName("Settings")
        self.btn_settings_top.clicked.connect(lambda: (self.settings.show(),
                                                       self.settings.raise_()))
        row.addWidget(self.btn_settings_top)
        self.btn_more = QtWidgets.QToolButton()
        # Every menu of the app is a button named for its content with a ▾
        # (Export, More), as on the Signal and Report pages.
        self.btn_more.setText("More")
        self.btn_more.setToolTip("Recording, settings, ML detector, view, help")
        self.btn_more.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        row.addWidget(self.btn_more)
        self.btn_settings = QtWidgets.QPushButton("Settings…", self)
        self.btn_settings.clicked.connect(lambda: (self.settings.show(), self.settings.raise_()))
        self.btn_settings.hide()
        self.btn_search = QtWidgets.QPushButton("Search", self)
        self.btn_search.clicked.connect(self.open_palette)
        self.btn_search.hide()
        self._analyzing = False
        self.analyses_done = 0              # Analyze runs ended (_analysis_chain_done)
        # Rarely used: reached from the menus, not the header.
        self.btn_recording = QtWidgets.QPushButton("Recording…", self)
        self.btn_recording.clicked.connect(self.show_recording_sheet)
        self.btn_recording.hide()
        self.btn_ml = QtWidgets.QPushButton("ML detector…", self)
        self.btn_ml.clicked.connect(self.open_ml_dialog)
        self.btn_ml.hide()
        # The running jobs: in the busy band under the context line.
        self.progress = QtWidgets.QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setFixedWidth(120)
        self.progress.setVisible(False)
        self.lbl_progress = QtWidgets.QLabel("")
        self.btn_cancel = QtWidgets.QPushButton("Cancel")
        self.btn_cancel.setVisible(False)
        self.btn_cancel.clicked.connect(self.cancel_jobs)
        return bar

    def _build_sidebar(self):
        from ecg.qt.widgets.shell import Sidebar
        side = Sidebar([
            ("Analysis", [(TAB_DETECTION, "Signal", "signal"), (TAB_HRV, "Rhythm & HRV", "heart"),
                          (TAB_TIME_COURSE, "Time course", "trend"),
                          (TAB_MORPHOLOGY, "Morphology", "beat"), (TAB_EVENTS, "Events", "alert"),
                          (TAB_BREATHING, "Breathing", "breath")]),
            ("Compare", [(TAB_COMPARE, "Segments", "split"), (TAB_GROUP, "Group", "group")]),
            ("Output", [(TAB_REPORT, "Report & exports", "report")]),
        ])
        side.selected.connect(lambda key: self.tabs.setCurrentWidget(self.tab_widgets[key]))
        legend = QtWidgets.QGridLayout()
        legend.setHorizontalSpacing(8)
        legend.setVerticalSpacing(4)
        self._legend_dots = []
        for r, text in enumerate(("Up to date", "Out of date", "Not computed")):
            dot = QtWidgets.QLabel()
            self._legend_dots.append(dot)
            legend.addWidget(dot, r, 0, QtCore.Qt.AlignmentFlag.AlignVCenter)
            lbl = QtWidgets.QLabel(text)
            lbl.setProperty("muted", True)
            legend.addWidget(lbl, r, 1)
        legend.setColumnStretch(1, 1)
        side.footer.addLayout(legend)
        self.btn_theme = QtWidgets.QPushButton("Dark mode")
        self.btn_theme.setProperty("flat", True)
        self.btn_theme.setStyleSheet("text-align: left; padding: 6px 4px;")
        self.btn_theme.clicked.connect(self.toggle_theme)
        side.footer.addWidget(self.btn_theme)
        return side

    def palette_commands(self) -> "list[tuple[str, str, Callable[[], None]]]":
        """What the search finds: the pages, the menus' commands, and the
        main actions of each page."""
        go = lambda key: (lambda: self.tabs.setCurrentWidget(self.tab_widgets[key]))
        cmds = [(f"Go to {item.text().replace('&&', '&')}", "page", go(key))
                for key, item in self.sidebar.items.items()]
        ex = self.figures.export_ctrl
        cmds += [
            ("Open a recording…", "Ctrl+O", self.open_dialog),
            ("Detect peaks", "Ctrl+D", self._shortcut_detect),
            ("Analyze", "Ctrl+R", self._shortcut_analyze),
            ("Save session", "Ctrl+S", lambda: self.session.save()),
            ("Detection settings", "Signal", lambda: (
                self.tabs.setCurrentWidget(self.detection), self.detection.cb_method.setFocus())),
            ("Check agreement", "Signal", self.detection.check_agreement),
            ("Review artifacts…", "Signal", self.detection.btn_review.click),
            ("Annotations…", "Signal", self.detection.btn_annotations.click),
            ("Noisy regions…", "Signal", self.detection.btn_noise.click),
            ("Compute epochs", "Time course", lambda: (
                self.tabs.setCurrentWidget(self.time_course), self.time_course.setCurrentIndex(0),
                self.figures.analysis_ctrl.compute_epochs())),
            ("Measure intervals", "Morphology", lambda: (
                self.tabs.setCurrentWidget(self.morphology), self.morphology.measure())),
            ("Classify events", "Events", lambda: (
                self.tabs.setCurrentWidget(self.events),
                self.figures.analysis_ctrl.run_arrhythmia_analysis())),
            ("Export Excel…", "Ctrl+E", ex.export_excel),
            ("Export PDF report…", "Report", ex.export_pdf_report),
            ("Export figures (ZIP)…", "Report", ex.export_zip),
            ("Export to Prism…", "Report", ex.export_prism),
            ("Export RR series (CSV)…", "Ctrl+Shift+E", ex.export_rr_csv),
            ("Recording: subject, experiment, notes…", "", self.show_recording_sheet),
            ("Settings…", "channel, filters, RR bounds", lambda: (self.settings.show(),
                                                                 self.settings.raise_())),
            ("ML detector…", "Tools", self.open_ml_dialog),
            ("Recent recordings…", "File", self.open_recent),
            ("Light / dark mode", "View", self.toggle_theme),
            ("Text size…", "View", self.choose_text_size),
            ("Keyboard shortcuts", "F1", self.show_shortcuts),
        ]
        return cmds

    def open_palette(self) -> None:
        from ecg.qt.widgets.shell import CommandPalette
        if getattr(self, "_palette", None) is None:
            self._palette = CommandPalette(self, self.palette_commands)
        self._palette.open_over(self.btn_search)

    def _build_tab_legend(self) -> QtWidgets.QWidget:
        """The legend of the tab dots, at the right of the tab bar (as Tk)."""
        box = QtWidgets.QWidget()
        row = QtWidgets.QHBoxLayout(box)
        row.setContentsMargins(0, 0, 16, 0)
        row.setSpacing(6)
        self._legend_dots_top = []
        for text in ("up to date", "out of date", "not computed"):
            dot = QtWidgets.QLabel()
            self._legend_dots_top.append(dot)
            row.addWidget(dot)
            lbl = QtWidgets.QLabel(text)
            lbl.setProperty("muted", True)
            row.addWidget(lbl)
            row.addSpacing(6)
        return box

    def _build_header_menus(self) -> None:
        """The header's menus: recent files, Export and More."""
        recent = QtWidgets.QMenu(self.btn_recent)
        recent.aboutToShow.connect(lambda: self._fill_recent_into(recent))
        self.btn_recent.setMenu(recent)
        ex = self.figures.export_ctrl
        export = QtWidgets.QMenu(self.btn_export)
        # The same words and order as every tab's export row: Excel, Prism, PDF.
        for text, fn in (("Excel…", ex.export_excel), ("Prism…", ex.export_prism),
                         ("PDF report…", ex.export_pdf_report),
                         ("Figures (ZIP)…", ex.export_zip),
                         ("RR series (CSV)…", ex.export_rr_csv),
                         ("Events (PDF)…", ex.export_arrhythmia_pdf), (None, None),
                         ("Report & exports page", lambda: self.tabs.setCurrentWidget(self.report))):
            if text is None:
                export.addSeparator()
                continue
            export.addAction(text).triggered.connect(lambda _c=False, f=fn: f())
        self.btn_export.setMenu(export)
        more = QtWidgets.QMenu(self.btn_more)
        for text, fn in (("Recording (subject, experiment, notes)…", self.show_recording_sheet),
                         ("Settings…", lambda: (self.settings.show(), self.settings.raise_())),
                         ("ML detector…", self.open_ml_dialog), (None, None),
                         ("Search commands…  Ctrl+K", self.open_palette),
                         ("Light / dark mode", self.toggle_theme),
                         ("Text size…", self.choose_text_size), (None, None),
                         ("Recent recordings…", self.open_recent),
                         ("Clear session cache…", self.clear_session_cache), (None, None),
                         ("Keyboard shortcuts  F1", self.show_shortcuts),
                         ("Open log folder", self.open_log_folder),
                         ("About", self.show_about)):
            if text is None:
                more.addSeparator()
                continue
            more.addAction(text).triggered.connect(lambda _c=False, f=fn: f())
        self.btn_more.setMenu(more)

    def _fill_recent_into(self, menu: QtWidgets.QMenu) -> None:
        self.menu_recent, kept = menu, self.menu_recent
        try:
            self._fill_recent_menu()
        finally:
            self.menu_recent = kept

    def _page_changed(self, index: int) -> None:
        w = self.tabs.widget(index)
        if w is self.breathing:                  # found when the tab opens
            QtCore.QTimer.singleShot(0, self.breathing.shown)
        for key, page in self.tab_widgets.items():
            if page is w:
                self.sidebar.select(key)

    def _file_chip_clicked(self) -> None:
        if self.recording.signal.filepath:
            self.show_recording_sheet()
        else:
            self.open_dialog()

    def show_recording_sheet(self) -> None:
        self.recording_sheet.show()
        self.recording_sheet.raise_()

    def apply_shell_palette(self, p) -> None:
        """The header's mark and the navigation icons, in the theme's colours."""
        from ecg.app.freshness import NOT_COMPUTED, OUT_OF_DATE, UP_TO_DATE
        from ecg.qt.widgets.shell import icon_pixmap, logo_pixmap, state_pixmap
        self.lbl_logo.setPixmap(logo_pixmap(p.ACCENT))
        self.lbl_chip_arrow.setPixmap(icon_pixmap("chevron_down", p.MUTED, 12, 2.4))
        self.sidebar.apply_palette(p)
        for dots in (self._legend_dots, getattr(self, "_legend_dots_top", [])):
            for dot, state in zip(dots, (UP_TO_DATE, OUT_OF_DATE, NOT_COMPUTED)):
                dot.setPixmap(state_pixmap(state, p))
        self._tab_state_shown.clear()

    # ── the primary action ─────────────────────────────────
    def refresh_primary(self) -> None:
        """Detect peaks with a recording, Analyze all with peaks (as Tk);
        Undo / Redo as the edits allow."""
        rec = self.recording
        rp = rec.detection.rpeaks_ok
        self.btn_detect_top.setEnabled(bool(rec.signal.filepath)
                                       and self.detection.btn_detect.isEnabled())
        chain = self.analyze_all_running()
        self.btn_analyze.setEnabled(chain or (rp is not None and len(rp) >= 5
                                              and not self._analyzing))
        d = rec.detection
        self.btn_undo_top.setEnabled(bool(d.edit_undo))
        self.btn_redo_top.setEnabled(bool(d.edit_redo))

    def refresh_saved(self) -> None:
        """Saved / not saved, in the header."""
        if not self.recording.signal.filepath:
            text = ""
        elif self.session_dirty:
            text = "Not saved"
        else:
            saved = getattr(self.session, "saved_at", None) or ""
            try:                                        # an ISO time: "Saved 14:02"
                import datetime as dt
                text = f"Saved {dt.datetime.fromisoformat(str(saved)):%H:%M}"
            except ValueError:
                text = ""
        if self.lbl_saved.text() != text:
            self.lbl_saved.setText(text)

    # ── recording ───────────────────────────────────────────
    def open_dialog(self) -> None:
        if not self.confirm_discard("Open another recording"):
            return
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Open a recording", "", FILE_FILTER)
        if path:
            self.open_path(path)

    def confirm_discard(self, action: str) -> bool:
        """Work not in the saved session (hand edits, annotations, noisy
        regions, breaths, segments, the Recording sheet, the LF band,
        results; ecg.app.unsaved): Save / Don't save / Cancel. True when
        *action* may go on."""
        from ecg.app import unsaved
        if not unsaved.has_unsaved_work(self.figures):
            return True
        B = QtWidgets.QMessageBox.StandardButton
        doing = {"Quit": "closing", "Open another recording": "opening another recording"}
        answer = QtWidgets.QMessageBox.question(
            self, "Save the session?",
            unsaved.leave_text(Path(self.recording.signal.filepath or "").name,
                               doing.get(action, action.lower())),
            B.Save | B.Discard | B.Cancel, B.Save)
        if answer == B.Cancel:
            return False
        if answer == B.Save:
            return self.session.save_now()
        return True

    def open_recent_path(self, path: str) -> None:
        """A recent file: the work not saved is asked about first."""
        if self.confirm_discard("Open another recording"):
            self.open_path(path)

    def open_path(self, path: str, check_session: bool = True,
                  channel: "Optional[str]" = None) -> None:
        """Make *path* the recording; results of jobs still running for the
        previous one are discarded when they land. *channel* (Choose… on the
        open file): load that channel directly, no session and no question."""
        if channel:
            self.figures.ent_channel.set(channel)
            self._channel_chosen_for = str(path)
            check_session = False
        self.cancel_jobs()
        self.generation += 1
        self.recording = Recording()
        self.recording.signal.filepath = str(path)
        self.session_dirty = False
        from ecg.app import unsaved
        unsaved.forget(self.figures)
        self.figures.freshness.reset()                 # SignalController.load_path
        self.figures.ui.computed_at = None
        self.figures.ui.peaks_edited_at = None
        self.figures._generation = self.generation
        self.rhythm.clear()
        self.morphology.results_changed()
        self.time_course.results_changed()
        self.events.clear()
        self.events.peaks_changed()
        self.lbl_file.setToolTip(str(path))
        # Notes, subject and sex from the file name, and the recent list
        # (SignalController.load_path); a saved session then restores its own.
        from ecg.services.recording_fields import autofill_subject_from_name
        self.recording_sheet.file_opened(str(path))
        kept_note = autofill_subject_from_name(self.figures, str(path))
        self.session.ctrl.add_recent(str(path))
        self.update_file_label()
        self.detection.file_opened()
        self.compare.file_opened()
        self.group.recording_changed()        # Add open recording… needs one
        self.breathing.file_opened()
        self.btn_save.setEnabled(False)
        self.refresh_primary()
        self.recording_changed.emit()
        self.set_status(kept_note or f"Opened {Path(path).name} — click Detect peaks",
                        warn=bool(kept_note))
        # No channel name is assumed: a saved session reopens on its own
        # channel; otherwise the channel is chosen (asked, or taken when the
        # file has one analysable channel), then the raw signal is shown.
        if channel:
            self.detection.load_raw()
            return
        self._channel_chosen_for = None
        if check_session:
            self.session.check(str(path), otherwise=self.choose_channel_and_load)
        else:
            self.choose_channel_and_load()

    # ── channel choice (Tom ECG Analysis 6.3: no "ECG" channel assumed) ──
    def needs_channel_choice(self) -> bool:
        """True while the open file's channel has not been chosen: neither
        picked (or taken) nor restored from a saved session."""
        s = self.recording.signal
        return bool(s.filepath) and s.channel is None \
            and getattr(self, "_channel_chosen_for", None) != s.filepath

    def choose_channel_and_load(self) -> None:
        """Choose the channel of the open file, then show its raw signal,
        then ask for its experiment (once per file)."""
        from ecg.app import experiment_controller

        def _chosen(_ch: str) -> None:
            self.detection.load_raw()
            experiment_controller.after_open(self.figures)
        self.choose_channel(_chosen)

    def ask_experiment(self) -> None:
        """The experiment dialog for the recording open (header button)."""
        from ecg.app import experiment_controller
        if self.recording.signal.filepath:
            experiment_controller.ask(self.figures)

    def show_experiment_dialog(self, filename: str, current: str,
                               on_choose: "Callable", on_rename: "Callable") -> None:
        """ecg.app.experiment_controller.ask's dialog: window-modal, its
        answer through *on_choose* / *on_rename*."""
        from ecg.qt.dialogs.experiment_dialog import ExperimentDialog
        old = getattr(self, "experiment_dialog", None)
        if old is not None:
            old.close()
        self.experiment_dialog = ExperimentDialog(
            self, filename, current, on_choose, on_rename=on_rename,
            busy=lambda: bool(self._active))
        self.experiment_dialog.open()

    def ask_channel(self, file_name: str, choices: "list[dict]", current: str
                    ) -> "Optional[str]":
        """The channel dialog (ecg.qt.dialogs.channel_dialog): the name
        picked, None when cancelled."""
        from ecg.app import experiment_controller
        from ecg.io import experiments as ex
        from ecg.qt.dialogs.channel_dialog import ChannelChoiceDialog
        path = self.recording.signal.filepath or ""
        # The experiment is asked in the same window when the file has none
        # yet (ecg.app.experiment_controller): one window, not two.
        ask_exp = bool(path) and experiment_controller.should_ask(self.figures, path)
        dlg = ChannelChoiceDialog(
            self, file_name, choices, current=current,
            experiments=ex.known() if ask_exp else None,
            experiment_current=str(self.figures.ent_project_name.get() or "").strip())
        dlg.exec()
        ch = dlg.chosen()
        exp = dlg.chosen_experiment()
        if ch is not None and exp is not None:
            experiment_controller.chosen_at_open(self.figures, path, exp)
        return ch

    def choose_channel(self, on_chosen: "Callable[[str], None]",
                       always_ask: bool = False) -> None:
        """List the open file's channels in the background, then let the
        user pick the one to analyse; *on_chosen(name)* once picked (the
        Channel field then holds it). A file with a single analysable
        channel takes it without asking; with none, nothing is loaded and
        the reason is shown. With "Open the most ECG-like channel directly"
        (Settings) the top channel is taken when it looks like an ECG;
        *always_ask* (Choose…) shows the list anyway."""
        from ecg.app.channel_choice import ECG_LIKE_SCORE
        from ecg.io import channel_prefs
        from ecg.io.loaders import list_channel_choices
        path = self.recording.signal.filepath
        if not path:
            return
        gen = self.generation
        name = Path(path).name

        def _done(choices: "list[dict]") -> None:
            if gen != self.generation or self.recording.signal.filepath != path:
                return
            ok = [c for c in choices if c.get("analysable")]

            def _take(ch: str) -> None:
                self._channel_chosen_for = path
                self.figures.ent_channel.set(ch)
                on_chosen(ch)

            if not ok:
                lines = "\n".join(f"  • {c['name']}: {c.get('reason')}" for c in choices)
                self.set_status(f"{name}: no channel can be analysed", warn=True)
                QtWidgets.QMessageBox.critical(
                    self, "No analysable channel",
                    f"No channel of {name} can be analysed.\n\n"
                    f"{lines or '  (no signal channel)'}")
                return
            if len(ok) == 1 and not always_ask:
                log.info("%s: only analysable channel %r taken", name, ok[0]["name"])
                _take(ok[0]["name"])
                return
            if not always_ask and channel_prefs.open_most_ecg_like() \
                    and ok[0].get("ecg_score", 0.0) >= ECG_LIKE_SCORE:
                log.info("%s: most ECG-like channel %r opened (preference)",
                         name, ok[0]["name"])
                self._auto_channel_note = (
                    f"Channel {ok[0]['name']} opened (looks most like an ECG) — "
                    "Choose… on the Recording sheet to change")
                _take(ok[0]["name"])
                return
            ch = self.ask_channel(name, choices, str(self.figures.ent_channel.get() or ""))
            if ch is None:
                self.set_status(f"No channel chosen for {name} — Choose… on the "
                                "Recording sheet to pick one", warn=True)
                return
            _take(ch)

        self.run_job("Reading the channels", list_channel_choices, path, progress=False,
                     on_done=_done)

    def change_channel(self) -> None:
        """Choose… (Recording sheet): pick another channel of the open file
        and load it in place of the current one (its peaks and results are
        dropped, after a confirmation when there are any)."""
        path = self.recording.signal.filepath
        if not path:
            QtWidgets.QMessageBox.warning(self, "No file", "Open a recording first.")
            return
        old = self.recording.signal.channel

        def _chosen(ch: str) -> None:
            if ch == old and self.recording.signal.raw is not None:
                return
            rec = self.recording
            if rec.detection.rpeaks_ok is not None or rec.analysis.results is not None:
                B = QtWidgets.QMessageBox.StandardButton
                answer = QtWidgets.QMessageBox.question(
                    self, "Change channel",
                    f"Load channel {ch} in place of {old}?\n\n"
                    "The peaks and results of the current channel are cleared "
                    "(a saved session is kept until you save again).", B.Yes | B.No, B.No)
                if answer != B.Yes:
                    self.figures.ent_channel.set(old or "")
                    return
            self.open_path(path, check_session=False, channel=ch)

        self.choose_channel(_chosen, always_ask=True)

    def subject(self) -> str:
        """The Subject ID of the Recording sheet (filled from the file name,
        as in Tk, unless typed there)."""
        return self.figures.ent_subject.get().strip()

    def update_file_label(self) -> None:
        """The header's file chip: name · channel · rate · subject, and the
        project (ECGApp._update_topbar_filename / _on_project_name_change)."""
        s = self.recording.signal
        if not s.filepath:
            self.lbl_file.setText("No recording")
            self.btn_experiment.hide()
            return
        text = Path(s.filepath).name
        if s.channel is not None:
            channel = str(s.channel)
            if len(channel) > 12:
                channel = channel.rsplit("_", 1)[-1]
            text += f" · {channel} · {s.fs:g} Hz"
        subject = self.subject()
        if subject:
            text += f" · {subject}"
        project = self.figures.ent_project_name.get().strip()
        if project:
            text = f"[{project}]  {text}"
        self.lbl_file.setText(text)
        self.btn_experiment.setText(f"Experiment: {project}" if project else "No experiment")
        self.btn_experiment.show()

    # ── Analyze ─────────────────────────────────────────────
    def open_ml_dialog(self) -> None:
        from ecg.qt.dialogs.ml_training import MLTrainingDialog
        MLTrainingDialog(self).exec()

    def results_restored(self) -> None:
        """Results brought back by a session: shown as after Analyze."""
        a = self.recording.analysis
        hr = a.results.get("hr") or {}
        n = len(self.figures._windowed_peaks() if self.figures._windowed_peaks() is not None else [])
        self.rhythm.lbl_info.setText(f"{n:,} beats analyzed · mean HR "
                                     f"{hr.get('mean', float('nan')):.1f} bpm (from the session)")
        self.morphology.results_changed()
        self.time_course.results_changed()
        self.figures.plot_ctrl.draw_all_results()
        QtCore.QTimer.singleShot(0, self.rhythm.refresh_charts)

    def peaks_changed(self) -> None:
        """Detection or a hand edit changed the peaks: results are stale."""
        self.session_dirty = True
        self.peaks_version += 1
        self.btn_save.setEnabled(self.recording.signal.filtered is not None)
        self.refresh_primary()
        if self.recording.analysis.results is None:
            self.rhythm.clear()
            self.morphology.results_changed()
        self.time_course.results_changed()
        self.events.peaks_changed()
        self.compare.peaks_changed()
        self.breathing.peaks_changed()

    def analysis_params(self) -> dict:
        """AnalysisController.run_analysis's snapshot."""
        ctl = self.figures.analysis_ctrl
        params = self.detection.params()
        params["hrv_rr_bounds"] = ctl.hrv_rr_bounds()
        params["break_tol_samples"] = ctl.break_tol_samples()
        params["noise_regions"] = [dict(r) for r in self.recording.analysis.noise_regions or []]
        return params

    def analyze_all(self) -> None:
        """Analyze all (the header button, Ctrl+R): the core analysis, then
        every other module in the background (ecg.qt.analyze_all); while the
        chain runs, the button reads Stop and stops it after the step under
        way."""
        from ecg.qt import analyze_all as aa
        chain = getattr(self, "_analyze_all", None)
        if chain is not None and chain.running:
            chain.cancel()
            return
        from ecg.io import analyze_all_prefs
        prefs = analyze_all_prefs.load()
        self._analyze_all = aa.AnalyzeAllPipeline(self, aa.build_steps(self, prefs),
                                                  aa.left_out_labels(prefs))
        self._analyze_all.start()
        self.refresh_primary()

    def analyze_all_running(self) -> bool:
        chain = getattr(self, "_analyze_all", None)
        return bool(chain is not None and chain.running)

    def _analyze_all_finished(self, chain: object) -> None:
        """The chain's end: the session saved when Settings ask for it
        ("Save the session when Analyze all ends"), unless it stopped early."""
        self.refresh_primary()
        from ecg.io import analyze_all_prefs
        if getattr(chain, "stopped", None) is None and \
                analyze_all_prefs.load().get(analyze_all_prefs.SAVE_SESSION, False) and \
                self.recording.signal.filtered is not None:
            self.session.save()

    def analyze(self) -> None:
        """Analyze: core analysis, then frequency and non-linear HRV, each
        drawn when it lands (as the Tk interface's chain)."""
        rec = self.recording
        d, s = rec.detection, rec.signal
        if d.rpeaks_ok is None or len(d.rpeaks_ok) < 5:
            self.set_status("Too few peaks — adjust the detection first.", warn=True)
            return
        # A slow rhythm beyond Max RR: offer a Max RR that keeps it, before
        # the parameters are read (AnalysisController.run_analysis does the same).
        self.figures.analysis_ctrl.offer_max_rr_for_slow_rhythm()
        self._analyzing = True
        self.refresh_primary()

        def _end() -> None:
            self._analyzing = False
            self.refresh_primary()
        self.run_job("Analyze", run_core_analysis, d.rpeaks_ok.copy(), s.filtered, s.fs,
                     self.analysis_params(), rec.analysis.artifact_report,
                     peaks_bound=True, on_done=self._core_done, on_end=_end)

    def _core_done(self, bundle: dict) -> None:
        """AnalysisController.on_analysis_done's state writes, then drawing."""
        a, d = self.recording.analysis, self.recording.detection
        a.results = bundle["results"]
        d.rpeaks_ok = bundle["rpeaks_ok"]
        a.artifact_report = bundle["artifact_report"]
        a.analysed_window = bundle.get("analysis_window")
        self.session_dirty = True
        # AnalysisController.on_analysis_done: the basis of the core results,
        # from the bundle (the correction can change the peaks).
        import datetime as dt
        from ecg.app.freshness import recorded_rr_bounds
        fresh = self.figures.freshness
        fresh.stamp("core", fresh.capture(window=a.analysed_window,
                                          rr_bounds=recorded_rr_bounds(a.results)))
        self.figures.ui.computed_at = dt.datetime.now().isoformat(timespec="seconds")
        self._auto_epochs = bool(bundle.get("auto_epochs", False))
        self.detection.refresh()
        hr = a.results.get("hr") or {}
        self.rhythm.lbl_info.setText(
            f"{len(bundle['rpeaks_analysed']):,} beats analyzed · mean HR "
            f"{hr.get('mean', float('nan')):.1f} bpm")
        self.morphology.results_changed()
        self.time_course.results_changed()
        self.morphology.wave_template()       # the saved default, first time (as Tk)
        self.figures.plot_ctrl.draw_core_results(
            on_complete=lambda: (self.rhythm.refresh_charts(), self._run_freq(
                then=lambda: self._run_nonlinear(then=self._analysis_chain_done))))

    def _run_freq(self, then: "Optional[Callable[[], None]]" = None) -> None:
        """Frequency HRV of the analysis window (AnalysisController.run_freq),
        then *then* once drawn: Analyze's chain, or nothing for Recompute."""
        self._freq_then = then
        ctl, s = self.figures.analysis_ctrl, self.recording.signal
        rp = self.figures._windowed_peaks()
        lo, hi = ctl.results_rr_bounds()
        self._freq_basis = self.figures.freshness.capture(rr_bounds=(lo, hi))
        self.figures.lbl_freq_status.configure(text="Computing…")
        self.run_job("Frequency HRV", analyse_hrv_freq, rp, s.fs, rr_min_ms=lo, rr_max_ms=hi,
                     breaks=ctl.hrv_breaks(), bands=ctl.get_freq_bands(),
                     peaks_bound=True, on_done=self._freq_done)

    def _freq_done(self, df) -> None:
        r = self.recording.analysis.results
        if r is None:
            return
        r["hrv_freq"] = df
        self.figures.freshness.stamp("frequency", self._freq_basis)
        text, color = self.figures.analysis_ctrl._freq_status(df, just_computed=True)
        self.figures.lbl_freq_status.configure(text=text.strip(), text_color=color)
        pc = self.figures.plot_ctrl
        pc.run_plot_chain([("PSD", lambda: pc.plot_psd(r)),
                           ("HRV tables (freq)", lambda: pc.plot_hrv_tables(r)),
                           ("Metrics", lambda: pc.plot_table_views(r)),
                           ("Charts", self.rhythm.refresh_charts)],
                          on_complete=self._freq_then)

    def _run_nonlinear(self, then: "Optional[Callable[[], None]]" = None) -> None:
        self._nonlin_then = then
        ctl, s = self.figures.analysis_ctrl, self.recording.signal
        rp = self.figures._windowed_peaks()
        lo, hi = ctl.results_rr_bounds()
        self._nonlin_basis = self.figures.freshness.capture(rr_bounds=(lo, hi))
        self.figures.lbl_nonlin_status.configure(text="Computing SampEn…")
        self.run_job("Non-linear HRV", analyse_hrv_nonlinear, rp, s.fs,
                     max_beats=ctl.entropy_cap(), rr_min_ms=lo, rr_max_ms=hi,
                     breaks=ctl.hrv_breaks(), peaks_bound=True,
                     on_done=self._nonlinear_done)

    def _nonlinear_done(self, df) -> None:
        r = self.recording.analysis.results
        if r is None:
            return
        r["hrv_nonlin"] = df
        self.figures.freshness.stamp("nonlinear", self._nonlin_basis)
        text, color = self.figures.analysis_ctrl._nonlin_status(df, just_computed=True)
        self.figures.lbl_nonlin_status.configure(text=text.strip(), text_color=color)
        pc = self.figures.plot_ctrl
        pc.run_plot_chain([("Non-linear metrics", lambda: pc.plot_nonlinear(r)),
                           ("Metrics", lambda: pc.plot_table_views(r)),
                           ("Charts", self.rhythm.refresh_charts)],
                          on_complete=self._nonlin_then)

    def refresh_tab_states(self) -> None:
        """ECGApp._refresh_tab_states: each tab's state (up to date, out of
        date, not computed) as a coloured dot on its head, why in its tooltip."""
        from ecg.app.context_fields import tab_states
        from ecg.app.freshness import NOT_COMPUTED, OUT_OF_DATE, UP_TO_DATE
        from ecg.app.tab_keys import TAB_MODULES
        from ecg.qt.widgets.shell import state_pixmap
        fresh = self.figures.freshness
        statuses = {m: fresh.status(m) for m in fresh.states()}
        rp = self.recording.detection.rpeaks_ok
        per_tab = tab_states({m: s.state for m, s in statuses.items()},
                             rp is not None and len(rp) > 0)
        breathing = getattr(self, "breathing", None)
        if breathing is not None:              # its own state (found, on which peaks)
            per_tab = dict(per_tab)
            per_tab[TAB_BREATHING] = breathing.state()
        p = theme.current()
        names = [self.tabs.tabText(i).replace("&&", "&") for i in range(self.tabs.count())]
        for tab, state in per_tab.items():
            if tab not in names:
                continue
            reasons: "list[str]" = []
            for m in TAB_MODULES.get(tab, ()):
                reasons += [f"{m.replace('_', ' ')}: {why}" for why in statuses[m].reasons]
                if state == UP_TO_DATE and statuses[m].state == NOT_COMPUTED:
                    reasons.append(f"{m.replace('_', ' ')}: not computed")
            if tab == TAB_BREATHING and state == OUT_OF_DATE:
                reasons.append(f"breaths {BREATHING_STALE}")
            i = names.index(tab)
            key = (state, tuple(reasons))
            if self._tab_state_shown.get(tab) == key:
                continue
            self._tab_state_shown[tab] = key
            pix = state_pixmap(state, p, 10)
            self.tabs.setTabIcon(i, QtGui.QIcon(pix))
            tip = f"{tab}: {state}" + ("\n" + "\n".join(reasons) if reasons else "")
            self.tabs.setTabToolTip(i, tip)
            self.sidebar.set_state(tab, state_pixmap(state, p), tip)
        # Group works across recordings: no state for this one, said by a
        # neutral dash (every tab head carries a mark).
        if TAB_GROUP in names and self._tab_state_shown.get(TAB_GROUP) != "no state":
            self._tab_state_shown[TAB_GROUP] = "no state"
            i = names.index(TAB_GROUP)
            self.tabs.setTabIcon(i, QtGui.QIcon(state_pixmap("no state", p, 10)))
            self.tabs.setTabToolTip(i, f"{TAB_GROUP}: works across recordings "
                                       "(no state for this one)")
        self._fit_tab_legend()          # the marks widen the tabs: room left?

    def refresh_banners(self) -> None:
        try:
            self.refresh_tab_states()
            self.refresh_saved()
        except Exception as exc:
            log.debug("tab states refresh failed: %s", exc, exc_info=True)
        w = self.tabs.currentWidget()
        refresh = getattr(w, "refresh_banner", None)
        if callable(refresh):
            try:
                refresh()
            except Exception as exc:       # a banner never breaks the window
                log.debug("banner refresh failed: %s", exc, exc_info=True)

    def recompute_freq(self) -> None:
        """Rhythm & HRV > Recompute frequency: on the current peaks, window
        and RR bounds (the core results kept)."""
        if not self._can_recompute():
            return
        self._run_freq(then=lambda: self.set_status("Frequency HRV recomputed"))

    def recompute_nonlinear(self) -> None:
        """Rhythm & HRV > Recompute non-linear (e.g. after an entropy cap change)."""
        if not self._can_recompute():
            return
        self._run_nonlinear(then=lambda: self.set_status("Non-linear HRV recomputed"))

    def compute_dfa(self) -> None:
        """Rhythm & HRV > Compute DFA (AnalysisController.run_dfa): DFA α1 /
        α2 and the MFDFA indices into the non-linear result, in the
        background; asked first when it would take over a minute."""
        from ecg.core.analysis import dfa_seconds_estimate, window_dfa
        from ecg.core.metric_table import MISSING, format_metric
        if not self._can_recompute():
            return
        r = self.recording.analysis.results
        nl = r.get("hrv_nonlin") if r else None
        if nl is None or getattr(nl, "empty", True):
            self.set_status("Compute the non-linear HRV first (Analyze or Recompute "
                            "non-linear).", warn=True)
            return
        ctl, s = self.figures.analysis_ctrl, self.recording.signal
        rp = self.figures._windowed_peaks()
        if rp is None or len(rp) < 13:
            self.set_status("Not enough peaks in the analysis window for DFA.", warn=True)
            return
        n_rr = int(nl.attrs.get("n_rr_valid") or len(rp) - 1)
        est = dfa_seconds_estimate(n_rr)
        if est > 60:
            mins = est / 60.0
            when = f"about {mins:.0f} minutes" if mins < 90 else f"about {mins / 60:.1f} hours"
            answer = QtWidgets.QMessageBox.question(
                self, "Compute DFA",
                f"DFA on {n_rr:,} RR intervals takes {when} (its time grows with the square "
                "of the number of beats: NeuroKit fits every window size from 12 beats to a "
                "tenth of the recording).\n\nCompute it now?")
            if answer != QtWidgets.QMessageBox.StandardButton.Yes:
                return
        lo, hi = ctl.results_rr_bounds()
        breaks = ctl.hrv_breaks()
        self.figures.lbl_nonlin_status.configure(
            text=f"Computing DFA on {n_rr:,} RR intervals…")
        self.rhythm.btn_dfa.setEnabled(False)

        def _done(values: dict) -> None:
            res = self.recording.analysis.results
            cur = res.get("hrv_nonlin") if res else None
            if cur is not nl:                 # the non-linear result was replaced
                log.info("DFA: dropped, the non-linear result changed while it ran")
                return
            for k, v in (values or {}).items():
                cur[k] = v
            cur.attrs["dfa_computed"] = True
            self.session_dirty = True
            text, color = ctl._nonlin_status(cur, just_computed=True)
            self.figures.lbl_nonlin_status.configure(text=text.strip(), text_color=color)
            a1 = format_metric("hrv_nonlin.HRV_DFA_alpha1", cur["HRV_DFA_alpha1"].values[0])
            a2 = (format_metric("hrv_nonlin.HRV_DFA_alpha2", cur["HRV_DFA_alpha2"].values[0])
                  if "HRV_DFA_alpha2" in cur.columns else MISSING)
            pc = self.figures.plot_ctrl
            pc.run_plot_chain([("Non-linear metrics", lambda: pc.plot_nonlinear(res)),
                               ("Metrics", lambda: pc.plot_table_views(res)),
                               ("Charts", self.rhythm.refresh_charts)],
                              on_complete=lambda: self.set_status(
                                  f"DFA done  α1 = {a1}  α2 = {a2}"))

        self.run_job("DFA", lambda progress_cb=None: window_dfa(
                         rp, s.fs, rr_min_ms=lo, rr_max_ms=hi, breaks=breaks),
                     on_done=_done, on_end=lambda: self.rhythm.btn_dfa.setEnabled(True),
                     peaks_bound=True)

    def _can_recompute(self) -> bool:
        if self.recording.analysis.results is None:
            self.set_status("Click Analyze first.", warn=True)
            return False
        rp = self.figures._windowed_peaks()
        if rp is None or len(rp) < 5:
            self.set_status("Not enough peaks in the analysis window.", warn=True)
            return False
        return True

    def _analysis_chain_done(self) -> None:
        """The end of Analyze; the epochs last when asked (Time course:
        "Compute automatically", AnalysisController.on_analysis_done)."""
        self.set_status("Analysis done")
        # Counted for the tests and the self-test: the status itself is soon
        # replaced (the epochs computed automatically after Analyze).
        self.analyses_done += 1
        chain = getattr(self, "_analyze_all", None)
        if chain is not None and chain.running:
            chain.core_ended = True             # the chain computes the epochs itself
            self._auto_epochs = False
            return
        if getattr(self, "_auto_epochs", False):
            self._auto_epochs = False
            # Computed in the background: the user stays on the tab shown.
            self.figures.analysis_ctrl.compute_epochs(show=False)

    def redraw_figures(self) -> None:
        """Every figure again in the current theme (after a theme change):
        those on screen now, the others when their tab is shown."""
        from ecg.qt.figure_host import FigureSlot
        from ecg.qt.widgets.mpl_canvas import MplCanvas
        slots = list(self.figures._slots.values())
        for slot in slots:
            slot.retheme()
        for w in QtWidgets.QApplication.allWidgets():       # the dialogs' figures
            if isinstance(w, MplCanvas) and not isinstance(w, FigureSlot) \
                    and w._draw_fn is not None:
                w.redraw()

    # ── jobs ────────────────────────────────────────────────
    def run_job(self, what: str, fn: Callable[..., Any], *args: Any,
                on_done: Callable[[Any], None],
                on_end: "Optional[Callable[[], None]]" = None, peaks_bound: bool = False,
                **kwargs: Any) -> Job:
        """Run ``fn(*args, progress_cb=..., **kwargs)`` in the background.
        *on_done(result)* runs on the main thread if the recording is still
        the one the job started on; *on_end()* always runs once it ends.

        Errors: a failing job is logged with its traceback and shown; an
        error while showing its result (in *on_done*) too -- the window and
        the state the job did not touch stay as they were. Several jobs may
        run at once: the progress row follows the newest, Cancel stops all.

        *peaks_bound*: the job computes from the current peaks; its result is
        dropped if they changed while it ran (a peak edit, the threshold, a
        new detection), instead of being shown for peaks no longer there."""
        gen = self.generation
        version = self.peaks_version
        job = Job(fn, *args, **kwargs)
        self._active.append((job, what))
        self._show_progress()
        log.info("job started: %s", what)

        def _guard(label: str, fn_: Callable[..., Any], *a: Any) -> None:
            try:
                fn_(*a)
            except Exception:
                import traceback
                exc = sys.exc_info()[1]
                self.errors.report(f"{what}: {label}", str(exc) or type(exc).__name__,
                                   traceback.format_exc())

        def _end() -> None:
            self._active = [(j, w) for j, w in self._active if j is not job]
            self._show_progress()
            if on_end is not None:
                _guard("finishing failed", on_end)

        def _finished(result: Any) -> None:
            log.info("job done: %s", what)
            _end()
            if gen != self.generation:
                self.set_status(f"{what}: result discarded — another recording was opened",
                                warn=True)
                return
            if peaks_bound and version != self.peaks_version:
                log.info("job result discarded (peaks changed): %s", what)
                self.set_status(f"{what}: result discarded — the peaks changed while it ran; "
                                "run it again", warn=True)
                return
            _guard("showing the result failed", on_done, result)

        def _failed(msg: str, tb: str) -> None:
            _end()
            self.set_status(f"{what} failed: {msg}", warn=True)
            if gen == self.generation:
                self.errors.report(f"{what} failed", msg, tb)
            else:
                log.error("%s failed (recording since closed): %s\n%s", what, msg, tb)

        def _cancelled() -> None:
            log.info("job cancelled: %s", what)
            _end()
            self.set_status(f"{what} cancelled", warn=True)

        job.signals.progress.connect(lambda pct, msg: self._progress(job, pct, msg))
        job.signals.finished.connect(_finished)
        job.signals.failed.connect(_failed)
        job.signals.cancelled.connect(_cancelled)
        return self.jobs.start(job)

    def _build_busy_band(self) -> QtWidgets.QFrame:
        band = QtWidgets.QFrame(objectName="Busy")
        row = QtWidgets.QHBoxLayout(band)
        row.setContentsMargins(16, 5, 16, 5)
        row.setSpacing(12)
        row.addWidget(self.lbl_progress)
        self.progress.setFixedWidth(260)
        self.progress.setTextVisible(True)
        row.addWidget(self.progress)
        self.lbl_elapsed = QtWidgets.QLabel("")
        self.lbl_elapsed.setProperty("muted", True)
        row.addWidget(self.lbl_elapsed)
        row.addWidget(self.btn_cancel)
        row.addStretch(1)
        band.hide()
        self._busy_since: "Optional[float]" = None
        self._elapsed_timer = QtCore.QTimer(self, interval=1000)
        self._elapsed_timer.timeout.connect(self._show_elapsed)
        return band

    def _show_elapsed(self) -> None:
        import time
        if self._busy_since is None:
            self.lbl_elapsed.setText("")
            return
        s = int(time.monotonic() - self._busy_since)
        self.lbl_elapsed.setText(f"{s} s" if s < 60 else f"{s // 60} min {s % 60:02d} s")

    def _show_progress(self) -> None:
        """The progress row: the newest running job (and how many others)."""
        import time
        busy = bool(self._active)
        self.progress.setVisible(busy)
        self.btn_cancel.setVisible(busy)
        if hasattr(self, "busy_band"):
            self.busy_band.setVisible(busy)
            if busy and self._busy_since is None:
                self._busy_since = time.monotonic()
                self._elapsed_timer.start()
            elif not busy:
                self._busy_since = None
                self._elapsed_timer.stop()
            self._show_elapsed()
        if not busy:
            self.lbl_progress.setText("")
            return
        job, what = self._active[-1]
        others = len(self._active) - 1
        self.progress.setValue(0)
        self.lbl_progress.setText(what + "…" + (f" (+{others} running)" if others else ""))

    def _progress(self, job: Job, pct: int, msg: str) -> None:
        if self._active and self._active[-1][0] is job:
            self.set_progress(pct, msg)

    def set_progress(self, pct: int, msg: str) -> None:
        """The progress row's value and text (the newest job's; the Tk
        controllers' _set_progress)."""
        if not self._active:
            return
        self.progress.setValue(int(pct))
        others = len(self._active) - 1
        self.lbl_progress.setText(msg + (f" (+{others} running)" if others else ""))

    def cancel_jobs(self) -> None:
        self.jobs.cancel_all()

    # ── status, theme ───────────────────────────────────────
    def resizeEvent(self, ev: QtGui.QResizeEvent) -> None:  # noqa: N802 (Qt name)
        """A narrow window: the header drops its version and "Not saved"
        (both in the tooltip of the file chip then) rather than cutting its
        buttons."""
        super().resizeEvent(ev)
        QtCore.QTimer.singleShot(0, self._fit_tab_legend)   # once the tabs have their width
        narrow = ev.size().width() < 1300
        if hasattr(self, "lbl_version"):
            self.lbl_version.setVisible(not narrow)
            self.lbl_saved.setVisible(not narrow)

    def _fit_tab_legend(self) -> None:
        """The tab legend shows only where it leaves room for every tab: it
        gives way rather than hide the last ones (the dots' meaning is in
        each tab's tooltip)."""
        if not hasattr(self, "_legend"):
            return
        bar = self.tabs.tabBar()
        hint = self._legend.sizeHint()
        last = bar.tabRect(bar.count() - 1).right() if bar.count() else 0
        fits = last + 16 + hint.width() <= self.tabs.width()
        if fits:
            g = bar.geometry()
            self._legend.setGeometry(self.tabs.width() - hint.width(),
                                     g.top() + (g.height() - hint.height()) // 2,
                                     hint.width(), hint.height())
            self._legend.raise_()
        self._legend.setVisible(fits)

    def set_status(self, text: str, warn: bool = False,
                   notice: "Optional[bool]" = None) -> None:
        """The status bar's message; a warning also rises as a notice over
        the page, where it is seen (the status bar alone was missed). While
        the notice shows, the status bar does not repeat it: the message
        goes there when the notice goes. *notice*: False keeps a warning in
        the status bar only (a routine note, e.g. a peak edited)."""
        p = theme.current()
        bar = self.statusBar()
        self._status_seq = getattr(self, "_status_seq", 0) + 1
        # A short message in the bar, the whole of it in its tooltip (a
        # long one was cut mid-sentence by the window's edge).
        bar.showMessage(status_short(text))
        bar.setToolTip(text if status_short(text) != text else "")
        if warn and text and notice is not False:
            # The message is the status bar's, shown there once the notice
            # goes (written in the background colour meanwhile).
            bar.setStyleSheet("color: transparent;")
            seq = self._status_seq

            def settle() -> None:
                if self._status_seq == seq:          # nothing newer meanwhile
                    bar.setStyleSheet(f"color: {theme.current().WARN_TEXT};")
            self.toast.show_text(text, on_hide=settle)
        else:
            bar.setStyleSheet(f"color: {p.WARN_TEXT if warn else p.MUTED};")

    def _shortcut_detect(self) -> None:
        if self.detection.btn_detect.isEnabled() and not self._typing():
            self.detection.detect()

    def _shortcut_analyze(self) -> None:
        if self.btn_analyze.isEnabled():
            self.analyze_all()

    def _shortcut_edit(self, redo: bool) -> None:
        """Ctrl+Z / Ctrl+Y: undo / redo a peak edit, where peaks are edited
        (Signal, Events); elsewhere it would change the peaks out of sight."""
        if self._typing():
            return
        if self.tabs.currentWidget() not in (self.detection, self.events):
            self.set_status("Ctrl+Z / Ctrl+Y undo and redo peak edits: open Signal to use them.",
                            warn=True)
            return
        (self.detection.redo if redo else self.detection.undo)()

    def _shortcut_page(self, direction: int) -> None:
        """PgUp / PgDn on the Signal page: one view back / on."""
        if self.tabs.currentWidget() is self.detection:
            self.detection.page(direction)

    def _shortcut_pan(self, direction: int) -> None:
        """← / →: move the Signal & Detection view by 70 % of its width; on
        Breathing, the previous / next flagged breath (none: the trace)."""
        if self._typing():
            return
        if self.tabs.currentWidget() is self.breathing:
            self.breathing.key("Left" if direction < 0 else "Right")
            return
        if self.tabs.currentWidget() is not self.detection:
            return
        t0, t1 = self.detection.plot.window()
        self.detection.go_to(t0 + direction * 0.7 * (t1 - t0))

    def _shortcut_signal(self, fn: "Callable[[Any], None]") -> None:
        """A Signal & Detection key ([ ] Delete Insert): on that tab only,
        and not while a text box takes the keys."""
        if self.tabs.currentWidget() is self.detection and not self._typing():
            fn(self.detection)

    def _shortcut_breath(self) -> None:
        """A on Breathing: add the possible breath of the long interval shown
        (the shortcut lives on the Breathing tab: A elsewhere is left alone)."""
        if self.tabs.currentWidget() is self.breathing and not self._typing():
            self.breathing.key("A")

    def _typing(self) -> bool:
        """A text box has the focus: Space and the arrows are typed there."""
        w = QtWidgets.QApplication.focusWidget()
        return isinstance(w, (QtWidgets.QLineEdit, QtWidgets.QAbstractSpinBox,
                              QtWidgets.QPlainTextEdit, QtWidgets.QTextEdit,
                              QtWidgets.QComboBox, QtWidgets.QAbstractItemView))

    def toggle_theme(self) -> None:
        app = QtWidgets.QApplication.instance()
        # Restyling every widget takes Qt a moment (most of a theme change):
        # a busy cursor says so; the figures then come in one by one.
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.CursorShape.WaitCursor)
        try:
            p = theme.apply(app, theme.LIGHT.name if theme.current().is_dark
                            else theme.DARK.name)
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        self.btn_theme.setText("Light mode" if p.is_dark else "Dark mode")
        sync_figure_theme(p.is_dark)
        self.apply_shell_palette(p)
        self._restyle_charts(p)
        self.redraw_figures()
        self._tab_state_shown.clear()          # the dots in the new colours
        theme.save_prefs()

    def set_chart_theme(self, name: str) -> None:
        """Settings > Chart colours: the charts and the figures (on screen
        and exported) in the colours of chart theme *name*, kept for the
        next runs. The interface's own colours do not change."""
        app = QtWidgets.QApplication.instance()
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.CursorShape.WaitCursor)
        try:
            p = theme.apply(app, theme.current().name, chart=name)
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        sync_figure_theme(p.is_dark)
        self._restyle_charts(p)
        self.redraw_figures()
        self._tab_state_shown.clear()
        theme.save_prefs()

    def _restyle_charts(self, p: "theme.Palette") -> None:
        """The charts' colours and text (their tick labels and titles follow
        the text size too)."""
        self.detection.apply_palette(p)
        self.rhythm.apply_palette(p)
        self.morphology.beat_chart.apply_palette(p)
        self.morphology.dist_charts.apply_palette(p)
        self.breathing.apply_palette(p)

    def choose_text_size(self) -> None:
        """View > Text size: the interface's text, kept for the next runs."""
        lo, hi = theme.FONT_SCALE_RANGE
        scale, ok = QtWidgets.QInputDialog.getDouble(
            self, "Text size", "Text size (× the default):", theme.font_scale(), lo, hi, 2)
        if ok:
            self.set_text_size(scale)

    def set_text_size(self, scale: float) -> None:
        p = theme.apply(QtWidgets.QApplication.instance(), theme.current().name, scale)
        self._restyle_charts(p)
        QtCore.QTimer.singleShot(0, self._fit_tab_legend)
        theme.save_prefs()

    def show_shortcuts(self) -> None:
        QtWidgets.QMessageBox.information(self, "Keyboard shortcuts", shortcuts_html())

    def clear_session_cache(self) -> None:
        """More > Clear session cache (SessionController.delete_session)."""
        from ecg.io.session import delete_session
        path = self.recording.signal.filepath
        if not path:
            return
        if QtWidgets.QMessageBox.question(
                self, "Clear session cache",
                f"Delete the saved session of {Path(path).name}? The recording itself is not "
                "touched.") != QtWidgets.QMessageBox.StandardButton.Yes:
            return
        if delete_session(path):
            self.session.saved_at = None
            self.set_status("Session cache deleted.")
        else:
            self.set_status("No session cache to delete.")

    def closeEvent(self, ev: QtGui.QCloseEvent) -> None:
        """Unsaved changes are offered for saving; the jobs running are
        cancelled (they stop at their next checkpoint) and waited for."""
        if not self.confirm_discard("Quit"):
            ev.ignore()
            return
        self.cancel_jobs()
        if not self.jobs.wait(5000):
            log.warning("jobs still running at exit")
        super().closeEvent(ev)
