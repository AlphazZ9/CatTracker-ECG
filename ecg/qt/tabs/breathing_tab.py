# -*- coding: utf-8 -*-
"""
ecg.qt.tabs.breathing_tab
-------------------------
The Breathing tab (still experimental), as the Tk version's: the breaths
found as the bursts of fast activity between the beats
(ecg.experimental.respiration), the settings auto-tuned for the recording,
the summary tiles, and four views -- the trace with the bursts and the
activity envelope, the breathing rate over time (with the heart rate), the
distributions with the two rules that flag a breath, and the rates around
the annotated events. Annotate Breath adds or removes a breath with a click,
Annotate Noise marks a noisy stretch with a drag; the flagged breaths bar steps
through what the rules flagged.

The breaths are kept in recording.analysis.breathing for Compare segments
and the Group table; they take no part in the other analyses. The session
keeps the settings, the edits and the noise stretches; the breaths are
found again with them when the tab opens. The figures are drawn by
ecg.app.breathing_view.
"""
from __future__ import annotations

import csv
import logging
from typing import TYPE_CHECKING, Any, Optional

import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets

from ecg.app import breathing_view as bv
from ecg.app.freshness import NOT_COMPUTED, OUT_OF_DATE, UP_TO_DATE
from ecg.app.hover_layer import layer_for
from ecg.experimental import breath_eval
from ecg.experimental import breath_hr as bh
from ecg.experimental import respiration as resp
from ecg.qt import theme
from ecg.qt.widgets.mpl_canvas import MplCanvas
from ecg.qt.widgets.shell import Segmented

if TYPE_CHECKING:
    from ecg.qt.main_window import MainWindow

log = logging.getLogger("ecg")

PLACEHOLDER = "Detect the peaks, then open this tab: the breaths are found between the beats."
STALE = "found on earlier peaks: Find breaths again"


class _ZipView:
    """The Breathing tab's canvas as the exports read a figure slot: the
    view on screen, as it is drawn."""

    def __init__(self, canvas: MplCanvas) -> None:
        self._canvas = canvas

    @property
    def fig(self) -> Any:
        return self._canvas.figure

    @property
    def _draw_fn(self) -> Any:
        return self._canvas._draw_fn


def _warn_css() -> str:
    return f"color: {theme.readable(theme.current().ORANGE)};"


def _small_button(text: str, tip: str = "", width: int = 0) -> QtWidgets.QPushButton:
    b = QtWidgets.QPushButton(text)
    b.setProperty("flat", True)
    if tip:
        b.setToolTip(tip)
    if width:
        b.setFixedWidth(width)
    return b


def _label(text: str = "", muted: bool = True) -> QtWidgets.QLabel:
    lbl = QtWidgets.QLabel(text)
    lbl.setProperty("muted", muted)
    return lbl


class _Tile(QtWidgets.QFrame):
    """One summary cell: label, value and its unit / note."""

    def __init__(self, label: str, unit: str) -> None:
        super().__init__(objectName="Card")
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(12, 8, 12, 8)
        lay.setSpacing(0)
        lay.addWidget(_label(label))
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(6)
        self.value = QtWidgets.QLabel("—")
        self.value.setProperty("role", "value")
        self.note = _label(unit)
        self.note.setWordWrap(True)
        row.addWidget(self.value, 0, QtCore.Qt.AlignmentFlag.AlignBottom)
        row.addWidget(self.note, 1, QtCore.Qt.AlignmentFlag.AlignBottom)
        lay.addLayout(row)
        self.unit = unit
        self.clicked: "Optional[Any]" = None

    def mousePressEvent(self, ev: Any) -> None:  # noqa: N802 (Qt name)
        if self.clicked is not None:
            self.clicked()
        super().mousePressEvent(ev)


class BreathingTab(QtWidgets.QWidget):
    """The Breathing page (BreathingTabMixin of the Tk version)."""

    def __init__(self, window: "MainWindow") -> None:
        super().__init__(window)
        self.win = window
        self._view = 0.0                 # s from the trace start
        self._width = bv.VIEW_S          # s of trace shown
        self._which = bv.V_TRACE
        self._cand_i = 0
        self._edit = False               # Annotate: Breath
        self._noise = False              # Annotate: Noise
        self._drag: "Optional[float]" = None
        self._drag_last: "Optional[float]" = None
        self._busy = False
        self._noise_used: list = []
        self._rate_span: "Optional[float]" = None
        self._rate_lo = 0.0
        self._cp_cache: "Optional[tuple]" = None
        self._removed: "list[tuple]" = []       # annotations a click removed, for Undo
        self._token = 0                  # bumped by a restore / a new file: older runs dropped
        # A: the possible breath, on this tab only (a window-wide shortcut
        # took the key from every other tab's tables and lists).
        QtGui.QShortcut(QtGui.QKeySequence("A"), self, activated=window._shortcut_breath,
                        context=QtCore.Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self._status_warn = False
        self._opened = False             # shown once: the breaths are found on open

        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.setSpacing(10)

        # ── the settings, the actions and the status ─────────────
        top = QtWidgets.QFrame(objectName="Card")
        bar = QtWidgets.QHBoxLayout(top)
        bar.setContentsMargins(12, 8, 12, 8)
        bar.setSpacing(6)
        self.ent: "dict[str, QtWidgets.QLineEdit]" = {}
        for key, label, val in (("lo", "Band (Hz)", resp.EMG_BAND_HZ[0]),
                                ("hi", "–", resp.EMG_BAND_HZ[1]),
                                ("pre", "Blank QRS (ms) −", resp.QRS_BLANK_MS[0]),
                                ("post", "+", resp.QRS_BLANK_MS[1]),
                                ("k", "k", 0.5)):
            bar.addWidget(_label(label))
            e = QtWidgets.QLineEdit(f"{val:g}")
            e.setFixedWidth(52)
            e.returnPressed.connect(lambda: self.run())
            bar.addWidget(e)
            self.ent[key] = e
        self.chk_subtract = QtWidgets.QCheckBox("Subtract beat")
        self.chk_subtract.setChecked(True)
        self.chk_subtract.setToolTip("Take the average beat off the signal (unticked: the beats "
                                     "are blanked out)")
        bar.addWidget(self.chk_subtract)
        self.btn_tune = QtWidgets.QPushButton("Auto-tune")
        self.btn_tune.setProperty("primary", True)
        self.btn_tune.setToolTip("Pick the blanking, the band and k for this recording, then "
                                 "find the breaths")
        self.btn_tune.clicked.connect(lambda: self.run(tune=True))
        self.btn_run = QtWidgets.QPushButton("Find breaths")
        self.btn_run.setToolTip("Find the breaths with the settings as typed")
        self.btn_run.clicked.connect(lambda: self.run())
        self.btn_csv = QtWidgets.QPushButton("Export CSV…")
        self.btn_csv.setEnabled(False)
        self.btn_csv.clicked.connect(self.export_csv)
        self.btn_help = QtWidgets.QPushButton("?")
        self.btn_help.setFixedWidth(30)
        self.btn_help.setToolTip("How the breaths are found, the flagged breaths and the annotations")
        self.btn_help.clicked.connect(self.show_help)
        for b in (self.btn_tune, self.btn_run, self.btn_csv, self.btn_help):
            bar.addWidget(b)
        bar.addStretch(1)
        self.lbl_status = _label("")
        self.lbl_status.setAlignment(QtCore.Qt.AlignmentFlag.AlignRight
                                     | QtCore.Qt.AlignmentFlag.AlignVCenter)
        bar.addWidget(self.lbl_status)
        lay.addWidget(top)

        # ── the summary tiles ────────────────────────────────────
        tiles = QtWidgets.QHBoxLayout()
        tiles.setSpacing(8)
        self.tiles: "dict[str, _Tile]" = {}
        for key, label, unit, _f in bv._TILES:
            t = _Tile(label, unit)
            if key == "review":
                t.clicked = self.goto_todo
                t.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
                t.setToolTip("Click: the first flagged breath outside noise")
            tiles.addWidget(t, 3 if key == "review" else 2)
            self.tiles[key] = t
        lay.addLayout(tiles)

        # ── the plot card ────────────────────────────────────────
        plot = QtWidgets.QFrame(objectName="Card")
        pl = QtWidgets.QVBoxLayout(plot)
        pl.setContentsMargins(12, 8, 12, 8)
        pl.setSpacing(6)
        nav = QtWidgets.QHBoxLayout()
        nav.setSpacing(6)
        self.seg_views = Segmented(list(bv.VIEWS))
        self.seg_views.buttons[0].setChecked(True)
        self.seg_views.group.buttonClicked.connect(lambda b: self.show_view(b.text()))
        nav.addWidget(self.seg_views)
        # Trace: stepping and the seconds shown
        self.nav_trace = QtWidgets.QWidget()
        nt = QtWidgets.QHBoxLayout(self.nav_trace)
        nt.setContentsMargins(8, 0, 0, 0)
        nt.setSpacing(4)
        for text, d, tip in (("◀◀", -6.0, "Six windows back"), ("◀", -1.0, "One window back"),
                             ("▶", 1.0, "One window on"), ("▶▶", 6.0, "Six windows on")):
            b = _small_button(text, tip, 36)
            b.clicked.connect(lambda _c=False, d=d: self.step(d))
            nt.addWidget(b)
        self.seg_width = Segmented([n for n, _s in bv.VIEW_SPANS])
        self.seg_width.group.buttonClicked.connect(lambda b: self.set_width(
            dict(bv.VIEW_SPANS)[b.text()]))
        self._sync_width_buttons()
        nt.addWidget(self.seg_width)
        nav.addWidget(self.nav_trace)
        # Rate over time: the span shown, stepping, the median line
        self.nav_rate = QtWidgets.QWidget()
        nr = QtWidgets.QHBoxLayout(self.nav_rate)
        nr.setContentsMargins(8, 0, 0, 0)
        nr.setSpacing(4)
        self.seg_rate = Segmented([n for n, _s in bv.RATE_SPANS])
        self.seg_rate.buttons[0].setChecked(True)
        self.seg_rate.group.buttonClicked.connect(lambda b: self.rate_zoom(b.text()))
        nr.addWidget(self.seg_rate)
        self.rate_steps = []
        for text, d in (("◀", -0.5), ("▶", 0.5)):
            b = _small_button(text, "Move by half the span", 32)
            b.clicked.connect(lambda _c=False, d=d: self.rate_step(d))
            nr.addWidget(b)
            self.rate_steps.append(b)
        self.chk_median = QtWidgets.QCheckBox("Median")
        self.chk_median.setChecked(True)
        self.chk_median.setToolTip("The median rate of the whole recording, dashed")
        self.chk_median.toggled.connect(lambda _on: self.draw())
        nr.addWidget(self.chk_median)
        nav.addWidget(self.nav_rate)
        # Around events: which annotations, the windows, the table to a CSV
        self.nav_evt = QtWidgets.QWidget()
        ne = QtWidgets.QHBoxLayout(self.nav_evt)
        ne.setContentsMargins(8, 0, 0, 0)
        ne.setSpacing(4)
        ne.addWidget(_label("Events"))
        self.cb_evt = QtWidgets.QComboBox()
        self.cb_evt.addItem("All")
        self.cb_evt.setMinimumWidth(150)
        self.cb_evt.activated.connect(lambda _i: self.draw())
        ne.addWidget(self.cb_evt)
        self.ent_evt: "dict[str, QtWidgets.QLineEdit]" = {}
        for key, label, val in (("pre", "Before (s)", bv.EVT_PRE_S),
                                ("post", "After (s)", bv.EVT_POST_S)):
            ne.addWidget(_label(label))
            e = QtWidgets.QLineEdit(f"{val:g}")
            e.setFixedWidth(48)
            e.returnPressed.connect(self.draw)
            ne.addWidget(e)
            self.ent_evt[key] = e
        self.btn_evt_csv = QtWidgets.QPushButton("Export events CSV…")
        self.btn_evt_csv.clicked.connect(lambda: self.export_events_csv())
        ne.addWidget(self.btn_evt_csv)
        nav.addWidget(self.nav_evt)
        nav.addStretch(1)
        pl.addLayout(nav)

        # a second line: where the view is, the edits and Annotate
        row2 = QtWidgets.QHBoxLayout()
        self.lbl_view = _label("")
        row2.addWidget(self.lbl_view, 1)
        self.lbl_edits = _label("")
        row2.addWidget(self.lbl_edits)
        self.btn_undo = _small_button("Undo", "Undo the last breath or noise annotation")
        self.btn_undo.clicked.connect(self.undo_edit)
        self.btn_undo.hide()
        row2.addWidget(self.btn_undo)
        row2.addWidget(_label("Annotate"))
        self.seg_annotate = Segmented(list(bv.ANNOTATE))
        self.seg_annotate.buttons[0].setChecked(True)
        self.seg_annotate.buttons[1].setToolTip("Click where a breath was missed to add one; "
                                                "click a breath's dot to remove it")
        self.seg_annotate.buttons[2].setToolTip("Drag over a stretch too noisy to trust; click a "
                                                "noise stretch to remove it")
        self.seg_annotate.group.buttonClicked.connect(lambda b: self.set_annotate(b.text()))
        row2.addWidget(self.seg_annotate)
        pl.addLayout(row2)

        # Flagged breaths bar: where the rules see something odd, one at a time
        self.check = QtWidgets.QFrame(objectName="Warning")
        ck = QtWidgets.QHBoxLayout(self.check)
        ck.setContentsMargins(10, 4, 10, 4)
        ck.setSpacing(6)
        head = _label("FLAGGED BREATHS")
        head.setStyleSheet("font-weight: 700;")
        ck.addWidget(head)
        for text, d in (("◀", -1), ("▶", 1)):
            b = _small_button(text, "The previous / next flagged breath (← →)", 32)
            b.clicked.connect(lambda _c=False, d=d: self.goto(d))
            ck.addWidget(b)
        self.lbl_cand = QtWidgets.QLabel("")
        ck.addWidget(self.lbl_cand)
        self.btn_maybe = QtWidgets.QPushButton("Add the possible breath")
        self.btn_maybe.setToolTip("Add the weak burst circled in the long interval as a breath (A)")
        self.btn_maybe.clicked.connect(self.add_maybe)
        ck.addWidget(self.btn_maybe)
        ck.addStretch(1)
        self.lbl_left = _label("")
        ck.addWidget(self.lbl_left)
        self.check.hide()
        pl.addWidget(self.check)

        self.canvas = MplCanvas()
        self.canvas.add_toolbar()
        self.canvas.canvas.wheel_always = True        # the page does not scroll: the wheel zooms
        self.canvas.set_placeholder(PLACEHOLDER)
        mc = self.canvas.canvas
        mc.mpl_connect("button_press_event", self._on_press)
        mc.mpl_connect("button_release_event", self._on_release)
        mc.mpl_connect("motion_notify_event", self._on_motion)
        mc.mpl_connect("scroll_event", self._on_scroll)
        mc.mpl_connect("figure_leave_event", lambda _e: self.unhover())
        pl.addWidget(self.canvas, 1)
        lay.addWidget(plot, 1)

        self._refind_timer = QtCore.QTimer(self, singleShot=True, interval=bv.BR_REFIND_MS)
        self._refind_timer.timeout.connect(self._refind)
        self._cp_timer = QtCore.QTimer(self, singleShot=True, interval=250)
        self._cp_timer.timeout.connect(self._coupling_now)
        self._cmp_timer = QtCore.QTimer(self, singleShot=True, interval=400)
        self._cmp_timer.timeout.connect(self._notify_compare)
        self._show_nav()

    # ── state ─────────────────────────────────────────────────────
    @property
    def analysis(self) -> Any:
        return self.win.recording.analysis

    def current(self) -> "Optional[resp.Breaths]":
        return self.analysis.breathing

    def review(self) -> "list[dict]":
        """What leaves breaths out of the analysis: the noise stretches (and
        an older session's decisions not turned into noise yet)."""
        return resp.exclusions(self.analysis)

    def edits(self) -> "list[dict]":
        return self.analysis.breathing_edits

    def noise(self) -> "list[tuple[float, float]]":
        return resp.noise_spans(self.edits())

    def search_noise(self) -> "list[tuple[float, float]]":
        """The noise stretches marked, and the gaps of missing samples (their
        automatic noisy regions, ecg.core.gaps): no breath is looked for on
        the bridge across a gap."""
        spans = list(self.noise())
        for r in getattr(self.analysis, "noise_regions", None) or []:
            if r.get("auto"):
                spans.append((float(r["t_start"]), float(r["t_end"])))
        return sorted(spans)

    def t0(self) -> float:
        t = self.win.recording.signal.time
        return float(t[0]) if t is not None and len(t) else 0.0

    def state(self) -> str:
        """The tab's state: not computed, or found on the current peaks
        (up to date) or on earlier ones (out of date)."""
        if self.current() is None:
            return NOT_COMPUTED
        rp = self.win.recording.detection.rpeaks_ok
        return UP_TO_DATE if self.analysis.breathing_basis == resp.peaks_basis(rp) else OUT_OF_DATE

    def is_current(self) -> bool:
        """Breaths found on the peaks there are now (Compare, Group)."""
        return self.state() == UP_TO_DATE

    def _settle_legacy(self) -> None:
        """An older session's decisions on the flagged events: the excluded
        ones become noise stretches, the others are dropped."""
        review = self.analysis.breathing_review
        res = self.current()
        if not review or res is None:
            return
        self.edits().extend(resp.legacy_noise(res, review))
        self.analysis.breathing_review = []

    # ── the window's events ───────────────────────────────────────
    def shown(self) -> None:
        """The tab was opened: find the breaths (auto-tuned, or with the
        session's settings) when there are beats and none yet."""
        rp = self.win.recording.detection.rpeaks_ok
        if self.current() is None and rp is not None and len(rp) and not self._busy:
            saved = self.analysis.breathing_settings
            if saved:
                self._set_entries(saved["band"], saved["blank_ms"], saved["k"])
                self.chk_subtract.setChecked(bool(saved.get("subtract", False)))
                self.run(tune=False, restored=bool(saved.get("tuned")))
            else:
                self.run(tune=True)
        else:
            self.refresh()

    def file_opened(self) -> None:
        """A new recording: nothing of the last one stays."""
        self._view, self._cand_i, self._rate_span, self._rate_lo = 0.0, 0, None, 0.0
        self._noise_used = []
        self._cp_cache = None
        self._removed = []
        self._token += 1
        self.set_annotate("Off")
        for e, v in zip(self.ent.values(), (resp.EMG_BAND_HZ[0], resp.EMG_BAND_HZ[1],
                                             resp.QRS_BLANK_MS[0], resp.QRS_BLANK_MS[1], 0.5)):
            e.setText(f"{v:g}")
        self.chk_subtract.setChecked(True)
        self.refresh()

    def peaks_changed(self) -> None:
        """New peaks: the breaths found before are now out of date (the
        state says so; Find breaths again)."""
        self.refresh()

    def restored(self) -> None:
        """A session was restored: its settings and edits are in the
        analysis; the breaths are found again when the tab is (or is) shown."""
        self._removed = []
        self._token += 1
        self.refresh()
        if self.win.tabs.currentWidget() is self:
            self.shown()

    # ── the heart with the breathing ──────────────────────────────
    def coupling(self, res: "Optional[resp.Breaths]", review: list, later: bool
                 ) -> "tuple[Optional[bh.Coupling], bool]":
        """(the heart-breathing coupling of *res*, whether it is known now);
        *later*: computed a moment after rather than now (an edit does not
        wait for it)."""
        rp = self.win.recording.detection.rpeaks_ok
        if res is None or rp is None:
            return None, True
        # The RR intervals HRV leaves out (removed, missed beats, noisy
        # regions, RR bounds) are left out of the coupling too.
        from ecg.io.breathing_export import rr_options, rr_options_key
        opts = rr_options(self.win.figures)
        key = (tuple((d.get("kind"), d.get("t"), d.get("ok"), d.get("t_start"), d.get("t_end"))
                     for d in review), resp.peaks_basis(rp), *rr_options_key(opts))
        hit = self._cp_cache
        if hit is not None and hit[0] is res and hit[1] == key:
            return hit[2], True
        if later:
            self._cp_timer.start()
            return None, False
        try:
            cp = bh.coupling(res, rp, float(self.win.recording.signal.fs), review, **opts)
        except Exception as exc:          # never stops the tab
            log.debug("breathing coupling: %s", exc)
            cp = None
        self._cp_cache = (res, key, cp)
        return cp, True

    def _coupling_now(self) -> None:
        cp, _k = self.coupling(self.current(), list(self.review()), later=False)
        self._show_coupling(cp)

    def _show_coupling(self, cp: "Optional[Any]") -> None:
        """The three coupling tiles: HR swing per breath, breath-HR coupling
        (phase locking), HF power at the breathing rate."""
        tile = self.tiles["rsa_bpm"]
        v = cp.rsa_bpm if cp is not None else float("nan")
        tile.value.setText(f"{v:.1f}" if np.isfinite(v) else "—")
        tile.value.setEnabled(True)
        lag = cp.lag_s if cp is not None else float("nan")
        tile.note.setText(tile.unit + (f"\nHR lags {lag:+.0f} s (r {cp.lag_r:.2f})"
                                       if cp is not None and np.isfinite(lag) else ""))
        tile = self.tiles["rsa_plv"]
        v = cp.plv if cp is not None else float("nan")
        tile.value.setText(f"{v:.2f}" if np.isfinite(v) else "—")
        tile.value.setEnabled(True)
        amp = cp.plv_amp_bpm if cp is not None else float("nan")
        where = (f" at {cp.plv_phase_pct:.0f} % of the cycle"
                 if cp is not None and np.isfinite(cp.plv_phase_pct) else "")
        tile.note.setText("0 = unrelated, 1 = the same swing every breath"
                          + (f"\n{amp:.1f} bpm{where} ({cp.plv_cycles} cycles)"
                             if cp is not None and np.isfinite(amp)
                             else f"\nunder {bh.PLV_MIN_CYCLES} breath cycles measured"))
        tile = self.tiles["br_hf_ms2"]
        v = cp.hf_ms2 if cp is not None else float("nan")
        tile.value.setText(f"{v:.2f}" if np.isfinite(v) else "—")
        tile.value.setEnabled(True)
        peak = cp.hf_ratio if cp is not None else float("nan")
        # Windows dropped because the breathing is past half the heart rate:
        # said, rather than the value just missing.
        n_alias = int(getattr(cp, "hf_aliased", 0) or 0) if cp is not None else 0
        tile.note.setText(tile.unit
                          + (f"\npeak ×{peak:.1f} the bands beside" if np.isfinite(peak) else "")
                          + (f"\n{n_alias} × {bh.HF_WIN_S:.0f} s left out: breathing past half "
                             "the heart rate" if n_alias else ""))

    # ── refresh ───────────────────────────────────────────────────
    def refresh(self, quick: bool = False) -> None:
        """The tiles, the flagged breaths bar, the status and the figure. *quick*
        (after an edit): the coupling tile follows a moment later."""
        state = self.state()
        if state != OUT_OF_DATE:
            self._settle_legacy()
        res = self.current()
        review = self.review()
        met = resp.breath_metrics(res, review=review)
        cands = resp.candidates(res)
        spans = resp.noise_spans(review)
        n_todo = sum(not resp.in_noise(c, spans) for c in cands)
        n_noise = len(cands) - n_todo
        met["review"] = float(n_todo) if res is not None else float("nan")
        cp, cp_known = self.coupling(res, review, later=quick)
        for key, _l, unit, fmt in bv._TILES:
            tile = self.tiles[key]
            if key in bv._COUPLING_TILES:
                if cp_known:
                    if key == "rsa_bpm":    # fills every coupling tile
                        self._show_coupling(cp)
                else:                       # being computed: the last value, dimmed
                    tile.value.setEnabled(False)
                continue
            v = met.get(key, float("nan"))
            tile.value.setText(fmt.format(v) if np.isfinite(v) else "—")
            if key == "review":
                tile.note.setText(f"of {len(cands)} flagged · {n_noise} in noise" if cands
                                  else "nothing flagged")
                tile.setToolTip("Click: the first flagged breath outside noise\n"
                                f"{bv.LONG_RULE}\n{bv.LARGE_RULE}")
                tile.value.setStyleSheet(_warn_css() if n_todo else "")
        self.btn_csv.setEnabled(res is not None and res.n > 0)
        self._update_check(cands, review)
        self._update_edit_bar()
        if hasattr(self.win, "refresh_tab_states"):
            self.win.refresh_tab_states()
        if res is None:
            if not self._busy:
                self._set_status("")
            self.lbl_view.setText("")
            self.canvas.clear()
            self.canvas.set_placeholder(PLACEHOLDER)
            return
        stale = state == OUT_OF_DATE
        tu = self.analysis.breathing_tuning
        st = self.analysis.breathing_settings or {}
        tuned = tu is not None or bool(st.get("tuned"))
        self._set_status(
            (f"rhythm {res.dominant_hz:.2f} Hz · "
             + ("auto-tuned" if tuned else "settings as typed")
             + (f"  ·  {len(mv)} stretch{'es' if len(mv) > 1 else ''} of movement "
                f"left out ({sum(b - a for a, b in mv):.1f} s: mark as noise to "
                "check)" if (mv := getattr(res, "movement", None)) else "")
             + (f"  ·  {STALE}" if stale else "")) if res.n
            else ("; ".join(res.notes) or "No breath found."),
            warn=stale or not res.n)
        self.draw()

    def _set_status(self, text: str, warn: bool = False) -> None:
        self.lbl_status.setText(text)
        self._status_warn = warn
        self.lbl_status.setStyleSheet(_warn_css() if warn else "")

    def tuning_text(self) -> str:
        tu = self.analysis.breathing_tuning
        st = self.analysis.breathing_settings or {}
        if tu is not None:
            return "Auto-tuned for this recording: " + tu.text()
        if st.get("tuned"):
            return "Auto-tuned settings, from the saved session."
        return "Settings as typed (no auto-tune)."

    def show_help(self) -> None:
        box = QtWidgets.QMessageBox(self)
        box.setWindowTitle("Breathing")
        box.setText(bv.HELP + "\n\n" + self.tuning_text())
        box.setIcon(QtWidgets.QMessageBox.Icon.Information)
        box.open()

    # ── the views ─────────────────────────────────────────────────
    def show_view(self, which: str) -> None:
        self._which = which
        for b in self.seg_views.buttons:
            if b.text() == which and not b.isChecked():
                b.setChecked(True)
        self._show_nav()
        self.draw()

    def _show_nav(self) -> None:
        self.nav_trace.setVisible(self._which == bv.V_TRACE)
        self.nav_rate.setVisible(self._which == bv.V_RATE)
        self.nav_evt.setVisible(self._which == bv.V_EVT)

    def _dur(self) -> float:
        x = self.win.recording.signal.raw
        return len(x) / float(self.win.recording.signal.fs) if x is not None else 0.0

    def draw(self) -> None:
        res = self.current()
        sig = self.win.recording.signal
        x = sig.raw
        if res is None or x is None:
            return
        fs = float(sig.fs)
        t0 = self.t0()
        dur = len(x) / fs
        width = self._width
        self._view = float(np.clip(self._view, 0.0, max(0.0, dur - width)))
        view = self._view
        which = self._which
        er, er_msg = (self.events_response() if which == bv.V_EVT else (None, ""))
        rate_span = self.rate_window(dur)
        show_median = self.chk_median.isChecked()
        if which == bv.V_TRACE:
            self.lbl_view.setText(f"{t0 + view:.1f}–{t0 + min(dur, view + width):.1f} s of "
                                  f"{t0:.0f}–{t0 + dur:.0f} s  (◀ ▶ one window, ◀◀ ▶▶ six; "
                                  "wheel to zoom)")
        elif which == bv.V_RATE:
            self.lbl_view.setText((f"{t0 + rate_span[0]:.0f}–{t0 + rate_span[1]:.0f} s · "
                                   if rate_span else "")
                                  + "wheel to zoom, click a time to see the trace there")
        elif which == bv.V_EVT:
            self.lbl_view.setText(er_msg or "onset: each annotation's start")
        elif which == bv.V_PHASE:
            self.lbl_view.setText("every breath cycle stretched to the same length, then averaged")
        elif which == bv.V_SWING:
            self.lbl_view.setText("one point per breath cycle: its swing against its own rate")
        else:
            self.lbl_view.setText("the two rules, drawn: the orange lines are the thresholds")
        rp = self.win.recording.detection.rpeaks_ok
        review = list(self.review())
        cur = self.cand()
        ev = bv._events(self.win.recording)
        edits = list(self.edits())
        xs = np.asarray(x)
        cp_view, cp_msg = None, ""
        if which in (bv.V_PHASE, bv.V_SWING):
            if rp is None or not len(rp):
                cp_msg = "Detect the beats first: the heart rate is read between them."
            elif self.state() == OUT_OF_DATE:
                cp_msg = "The breaths were found on earlier peaks: Find breaths again."
            else:
                cp_view, _known = self.coupling(res, review, later=False)
        self.unhover()
        self.canvas.update_figure(
            lambda fig: bv.draw_breathing(fig, res, xs, fs, t0, view, rp, which, review, cur,
                                          ev, edits, rate_span, show_median, er, er_msg, width,
                                          cp_view, cp_msg))

    # ── Around events ─────────────────────────────────────────────
    def events_response(self) -> "tuple[Optional[bh.EventResponse], str]":
        """(the rates around the events chosen, or None and why not). The
        label choices follow the annotations."""
        from ecg.app.event_locked_view import annotation_label_options
        anns = list(self.analysis.annotations or ())
        opts = annotation_label_options(anns)
        if [self.cb_evt.itemText(i) for i in range(self.cb_evt.count())] != opts:
            keep = self.cb_evt.currentText()
            self.cb_evt.blockSignals(True)
            self.cb_evt.clear()
            self.cb_evt.addItems(opts)
            self.cb_evt.setCurrentIndex(max(0, self.cb_evt.findText(keep)))
            self.cb_evt.blockSignals(False)
        res = self.current()
        if res is None:
            return None, "Find the breaths first."
        if not anns:
            return None, ("No annotation: mark each event (a stimulation, an injection) "
                          "with an annotation (Signal page, More › Annotations); its start "
                          "is the onset.")
        try:
            pre = float(self.ent_evt["pre"].text())
            post = float(self.ent_evt["post"].text())
            if pre <= 0 or post <= 0:
                raise ValueError
        except ValueError:
            return None, "Before and After must be numbers of seconds above 0."
        t0 = self.t0()
        events, others, durs = bv.events_in_trace(anns, self.cb_evt.currentText(), t0)
        if not events:
            return None, "No annotation with this label."
        try:
            er = bh.around_events(res, events, self.review(), self.win.recording.detection.rpeaks_ok,
                                  float(self.win.recording.signal.fs), pre, post,
                                  other_onsets=others, durations=durs)
        except ValueError as exc:
            return None, str(exc)
        return er, ""

    def export_events_csv(self, path: "Optional[str]" = None) -> int:
        """The per-event table of Around events to a CSV; the rows written."""
        er, msg = self.events_response()
        if er is None:
            self.lbl_view.setText(msg)
            return 0
        if path is None:
            path, _f = QtWidgets.QFileDialog.getSaveFileName(
                self, "Export the events", "breathing_events.csv", "CSV (*.csv)")
            if not path:
                return 0
        rows = bh.event_rows(er, self.t0())
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
        self.win.set_status(f"{len(rows)} events written to {path}")
        return len(rows)

    # ── Rate over time: zoom ──────────────────────────────────────
    def rate_window(self, dur: float) -> "Optional[tuple[float, float]]":
        """(start, end) of the rate shown, in s from the start; None: all."""
        span = self._rate_span
        if span is None or span >= dur:
            self._rate_span = None
            for b in self.rate_steps:
                b.setEnabled(False)
            return None
        for b in self.rate_steps:
            b.setEnabled(True)
        self._rate_lo = float(np.clip(self._rate_lo, 0.0, dur - span))
        return self._rate_lo, self._rate_lo + span

    def _sync_rate_buttons(self) -> None:
        name = next((n for n, s in bv.RATE_SPANS if s == self._rate_span), None)
        self.seg_rate.group.setExclusive(False)
        for b in self.seg_rate.buttons:
            b.setChecked(b.text() == name)
        self.seg_rate.group.setExclusive(True)

    def rate_zoom(self, name: str) -> None:
        """A span from the buttons, centred on the middle of what is shown."""
        span = dict(bv.RATE_SPANS).get(name)
        old = self._rate_span
        dur = self._dur()
        mid = (self._rate_lo + old / 2 if old
               else min(dur, self._view + self._width / 2))
        self._rate_span = span
        if span:
            self._rate_lo = mid - span / 2
        self._sync_rate_buttons()
        self.draw()

    def rate_step(self, d: float) -> None:
        if self._rate_span:
            self._rate_lo += d * self._rate_span
            self.draw()

    # ── Trace: zoom and stepping ──────────────────────────────────
    def _sync_width_buttons(self) -> None:
        name = next((n for n, w in bv.VIEW_SPANS if abs(w - self._width) < 1e-9), None)
        self.seg_width.group.setExclusive(False)
        for b in self.seg_width.buttons:
            b.setChecked(b.text() == name)
        self.seg_width.group.setExclusive(True)

    def set_width(self, width: float, at: "Optional[float]" = None) -> None:
        """Show *width* s of trace, the time *at* (s from the trace start;
        None: the middle of the view) kept where it is on the screen."""
        old = self._width
        width = float(np.clip(width, bv.VIEW_MIN_S, bv.VIEW_MAX_S))
        if at is None:
            at = self._view + old / 2
        frac = float(np.clip((at - self._view) / old, 0.0, 1.0)) if old > 0 else 0.5
        self._width = width
        self._view = at - frac * width
        self._sync_width_buttons()
        self.draw()

    def step(self, d: float) -> None:
        self._view += d * self._width
        self.draw()

    # ── the mouse ─────────────────────────────────────────────────
    def _tool_on(self) -> bool:
        tb = self.canvas.toolbar
        return tb is not None and bool(getattr(tb, "mode", ""))

    def _on_scroll(self, event: Any) -> None:
        """The wheel zooms around the time under the pointer: the trace's
        window, or the span of the rate."""
        if event.xdata is None or self._which not in (bv.V_TRACE, bv.V_RATE):
            return
        f = 0.5 if getattr(event, "button", "up") == "up" else 2.0
        t0 = self.t0()
        if self._which == bv.V_TRACE:
            self.set_width(self._width * f, float(event.xdata) - t0)
            return
        dur = self._dur()
        if dur <= 0:
            return
        at = float(event.xdata) - t0
        old = self._rate_span or dur
        lo = self._rate_lo if self._rate_span else 0.0
        span = float(np.clip(old * f, bv.RATE_MIN_SPAN, dur))
        self._rate_lo = at - (at - lo) * span / old
        self._rate_span = None if span >= dur else span
        self._sync_rate_buttons()
        self.draw()

    def _on_press(self, event: Any) -> None:
        """A click on the rate: the trace at that time. On the trace, with
        Annotate Breath: add a breath there or remove the one clicked; with
        Annotate Noise: the start of a drag."""
        if event.inaxes is None or event.xdata is None or event.button != 1 or self._tool_on():
            return
        t0 = self.t0()
        if self._which == bv.V_TRACE and self._noise:
            self._drag = self._drag_last = float(event.xdata) - t0
            return
        if self._which == bv.V_TRACE and self._edit:
            self.edit_at(float(event.xdata) - t0, pick_s=bv.pick_s(event),
                         exact=bv.shift_held(event))
            return
        if self._which == bv.V_RATE:
            self._view = float(event.xdata) - t0 - self._width / 2
            self.show_view(bv.V_TRACE)

    def _on_release(self, event: Any) -> None:
        """The end of a Noise drag: a noise stretch; a click: the noise
        stretch clicked removed."""
        start = self._drag
        self._drag = None
        if start is None or not self._noise:
            return
        end = (float(event.xdata) - self.t0() if event.xdata is not None
               and event.inaxes is not None else (self._drag_last or start))
        self.unhover()
        if self.noise_at(start, end):
            self.after_edit()

    def noise_at(self, start: float, end: float) -> bool:
        """A Noise drag from *start* to *end* (s from the trace start): a
        noise stretch; shorter than NOISE_MIN_S (a click): the stretch there
        removed. False: nothing changed."""
        a, b = sorted((float(start), float(end)))
        edits = self.edits()
        if b - a >= bv.NOISE_MIN_S:
            edits.append({"op": resp.NOISE_OP, "t_start": round(a, 4), "t_end": round(b, 4)})
            return True
        hit = [i for i, e in enumerate(edits) if e.get("op") == resp.NOISE_OP
               and float(e["t_start"]) <= a <= float(e["t_end"])]
        if not hit:
            return False
        self._removed.append((hit[-1], edits.pop(hit[-1]), len(edits)))
        return True

    def _on_motion(self, event: Any) -> None:
        """With Annotate on, on the trace: what a click there would do, drawn
        under the pointer without redrawing the figure (ecg.app.hover_layer)."""
        if (not (self._edit or self._noise) or self._which != bv.V_TRACE
                or event.inaxes is None or event.xdata is None or self._tool_on()):
            self.unhover()
            return
        res = self.current()
        if res is None:
            return
        t0 = self.t0()
        at = float(event.xdata) - t0
        if self._noise:
            if self._drag is not None:
                self._drag_last = at
                a, b = sorted((self._drag, at))
                pv = {"op": "noise", "t_on": a, "t_off": b}
            else:
                hit = [sp for sp in self.noise() if sp[0] <= at <= sp[1]]
                pv = ({"op": "unnoise", "t_on": hit[-1][0], "t_off": hit[-1][1], "t": at}
                      if hit else {"op": "noise?", "t": at})
            key = (pv["op"], round(pv.get("t_on", pv.get("t", 0.0)), 3),
                   round(pv.get("t_off", 0.0), 3))
            layer_for(self.canvas).show(key, lambda fig: bv.noise_hover_marker(fig, pv, t0))
            return
        pv = resp.edit_preview(res, at, bv.pick_s(event), bv.shift_held(event))
        key = (pv["op"], round(pv["t"], 3), bool(pv.get("exact")), id(res))
        layer_for(self.canvas).show(key, lambda fig: bv.breath_hover_marker(fig, res, pv, t0))

    def unhover(self) -> None:
        layer_for(self.canvas).hide()

    # ── the annotations ───────────────────────────────────────────
    def set_annotate(self, mode: str) -> None:
        """Annotate Off, Breath or Noise; either of the two shows the Trace."""
        self._edit = mode == "Breath"
        self._noise = mode == "Noise"
        self._drag = None
        for b in self.seg_annotate.buttons:
            if b.text() == mode and not b.isChecked():
                b.setChecked(True)
        self.unhover()
        if mode != "Off" and self._which != bv.V_TRACE:
            self.show_view(bv.V_TRACE)
        self._update_edit_bar()

    def edit_at(self, t: float, pick_s: float = resp.EDIT_MATCH_S,
                exact: bool = False) -> None:
        """Add a breath at *t* (s from the trace start), or remove the one
        there (within *pick_s*); *exact* (Shift+click): add one right there."""
        res = self.current()
        if res is None:
            return
        edits = self.edits()
        before = list(edits)
        if resp.toggle_edit(edits, res, t, pick_s, exact) == "exists":
            self.lbl_edits.setText("a breath is already at the top of the activity there: "
                                   "click its dot to remove it, or Shift+click to add one "
                                   "exactly where you click")
            self.lbl_edits.setStyleSheet(_warn_css())
            return
        if len(edits) < len(before):
            # A breath the user had added, clicked away: its addition left
            # the list; Undo puts it back where it was (not the last edit).
            i = next((j for j, (a, b) in enumerate(zip(before, edits)) if a is not b),
                     len(edits))
            self._removed.append((i, before[i], len(edits)))
        self.after_edit()

    def undo_edit(self) -> None:
        """Undo the last annotation: a noise stretch, or a breath added by the
        user, removed by a click comes back; otherwise the last edit goes."""
        edits = self.edits()
        if self._removed and self._removed[-1][2] == len(edits):
            i, e, _n = self._removed.pop()
            edits.insert(i, e)
        elif edits:
            edits.pop()
        else:
            return
        self.after_edit()

    def apply_edits(self) -> None:
        """breathing = the breaths as found with the user's edits applied."""
        det = self.analysis.breathing_detected
        if det is None:
            det = self.analysis.breathing
            self.analysis.breathing_detected = det
        if det is not None:
            self.analysis.breathing = resp.apply_edits(det, self.edits())

    def after_edit(self, redraw: bool = True) -> None:
        if self.search_noise() != self._noise_used:
            self._refind_timer.start()           # found again once the user pauses
        self.apply_edits()
        self.win.session_dirty = True
        if redraw:
            self.refresh(quick=True)
        self._cmp_timer.start()

    def _refind(self) -> None:
        """The noise stretches changed since the breaths were found: find
        them again with the same settings, none looked for in the noise."""
        if self._busy:
            self._refind_timer.start()
            return
        if self.current() is not None and self.search_noise() != self._noise_used:
            # Same settings as the breaths shown, not what the boxes hold now
            # (typed without Find breaths).
            st = self.analysis.breathing_settings or {}
            self.run(tune=False, restored=bool(st.get("tuned")), settings=st or None)

    def _notify_compare(self) -> None:
        refresh = getattr(self.win.compare, "breathing_changed", None)
        if refresh is not None:
            refresh()

    def _update_edit_bar(self) -> None:
        ed = self.edits()
        n_add = sum(e.get("op") == "add" for e in ed)
        n_rem = sum(e.get("op") == "remove" for e in ed)
        n_noise = sum(e.get("op") == resp.NOISE_OP for e in ed)
        parts = ([f"{n_add} added"] if n_add else []) + ([f"{n_rem} removed"] if n_rem else []) \
            + ([f"{n_noise} noise"] if n_noise else [])
        on = self._edit or self._noise
        if on:
            text = ("click: add a breath · click a dot: remove it" if self._edit
                    else "drag: mark noise · click a noise stretch: remove it")
            if parts:
                text = " · ".join(parts) + "  —  " + text
        else:
            text = " · ".join(parts) + (" by you" if parts else "")
            agree = self.agreement()
            if agree:
                text += "  —  " + agree
        self.lbl_edits.setText(text)
        self.lbl_edits.setStyleSheet(_warn_css() if on else "")
        self.btn_undo.setVisible(bool(ed))

    def agreement(self) -> str:
        """How much correcting the detection needed, once breaths were added
        or removed: the share of the user's breaths it found, and of its own
        the share kept."""
        if not any(e.get("op") in ("add", "remove") for e in self.edits()):
            return ""
        sc = breath_eval.correction_score(self.analysis.breathing_detected, self.current(),
                                          self.noise())
        if not sc or not sc["n_ref"] or not sc["n_det"]:
            return ""
        return (f"detection found {100 * sc['sensitivity']:.0f} % of your breaths, "
                f"{100 * sc['ppv']:.0f} % of its own kept")

    # ── the flagged breaths ────────────────────────────────────────────────
    def cand(self) -> "Optional[dict]":
        cands = resp.candidates(self.current())
        if not cands:
            return None
        self._cand_i = int(np.clip(self._cand_i, 0, len(cands) - 1))
        return cands[self._cand_i]

    def _update_check(self, cands: "list[dict]", review: "list[dict]") -> None:
        if not cands:
            self.check.hide()
            return
        self.check.show()
        c = self.cand()
        assert c is not None
        spans = resp.noise_spans(review)
        noisy = resp.in_noise(c, spans)
        what = (f"{c['ratio']:.1f}× the median interval around it" if c["kind"] == "interval"
                else f"{c['ratio']:.1f}× the median burst")
        self.lbl_cand.setText(f"{bv.KIND_NAME[c['kind']].capitalize()} {self._cand_i + 1} of "
                              f"{len(cands)} · {self.t0() + c['t']:.2f} s · {what}"
                              + (" · in noise" if noisy else ""))
        self.lbl_cand.setProperty("muted", noisy)
        self.lbl_cand.setStyleSheet("" if noisy else f"color: {theme.readable(bv.FLAG_COL)}; font-weight: 600;")
        self.btn_maybe.setVisible(c.get("maybe") is not None and not noisy)
        n_todo = sum(not resp.in_noise(k, spans) for k in cands)
        self.lbl_left.setText(f"{n_todo} flagged breath{'s' if n_todo != 1 else ''} outside noise · "
                              "keys ← → A" if n_todo else "every flagged breath is in noise")

    def goto(self, d: int, idx: "Optional[int]" = None, refresh: bool = False) -> None:
        """The previous / next flagged breath (or the one at *idx*), in the middle of
        the trace."""
        cands = resp.candidates(self.current())
        if not cands:
            return
        i = (self._cand_i + d) if idx is None else idx
        self._cand_i = int(i) % len(cands)
        c = cands[self._cand_i]
        self._view = (c["t"] + c["t_end"]) / 2 - self._width / 2
        self._which = bv.V_TRACE
        self.seg_views.buttons[0].setChecked(True)
        self._show_nav()
        if refresh:
            self.refresh(quick=True)
            return
        self._update_check(cands, self.review())
        self.draw()

    def goto_todo(self, refresh: bool = False) -> None:
        """The first flagged breath outside noise (else the first one)."""
        cands = resp.candidates(self.current())
        if not cands:
            if refresh:
                self.refresh(quick=True)
            return
        spans = resp.noise_spans(self.review())
        todo = [i for i, c in enumerate(cands) if not resp.in_noise(c, spans)]
        self.goto(0, (todo or [0])[0], refresh=refresh)

    def key(self, key: str) -> bool:
        """← → the previous / next flagged breath (none: the trace, one window); A the
        possible breath of the long interval shown. True: handled."""
        has = bool(resp.candidates(self.current()))
        if key in ("Left", "Right"):
            d = -1 if key == "Left" else 1
            if has and self.check.isVisible():
                self.goto(d)
            elif self._which == bv.V_TRACE:
                self.step(d)
            return True
        if key == "A" and has:
            self.add_maybe()
            return True
        return False

    def add_maybe(self) -> None:
        """Add the possible breath of the long interval shown (an edit, undone
        with Undo), then the next flagged breath outside noise."""
        c = self.cand()
        if c is None or c.get("maybe") is None:
            return
        if resp.toggle_edit(self.edits(), self.current(), float(c["maybe"])) == "exists":
            return
        self.after_edit(redraw=False)
        self.goto_todo(refresh=True)

    # ── computing ─────────────────────────────────────────────────
    def params(self) -> "tuple[tuple[float, float], tuple[float, float], float]":
        try:
            lo, hi, pre, post, k = (float(self.ent[n].text())
                                    for n in ("lo", "hi", "pre", "post", "k"))
        except ValueError:
            raise ValueError("Every setting must be a number.") from None
        if not (0 < lo < hi) or k <= 0 or pre < 0 or post < 0:
            raise ValueError("The band must be 0 < low < high, the blanking ≥ 0 and k > 0.")
        return (lo, hi), (pre, post), k

    def _set_entries(self, band: Any, blank: Any, k: float) -> None:
        for key, val in (("lo", band[0]), ("hi", band[1]), ("pre", blank[0]),
                         ("post", blank[1]), ("k", k)):
            self.ent[key].setText(f"{float(val):g}")

    def run(self, tune: bool = False, restored: bool = False,
            settings: "Optional[dict]" = None) -> None:
        """Find the breaths with the settings typed, or (*tune*) with the ones
        auto_tune picks for this recording (then written in the boxes), or
        with *settings* (breathing_settings: band, blank_ms, k, subtract)."""
        if self._busy:
            return
        try:
            if settings:
                band = tuple(float(v) for v in settings["band"])
                blank = tuple(float(v) for v in settings["blank_ms"])
                k = float(settings["k"])
            else:
                band, blank, k = self.params()
            x, fs, rp, _t0 = bv.recording_inputs(self.win.recording)
        except ValueError as exc:
            self._set_status(str(exc), warn=True)
            return
        self._busy = True
        for b in (self.btn_run, self.btn_tune):
            b.setEnabled(False)
        self._set_status("Choosing the settings for this recording…" if tune
                         else "Looking for the breathing bursts…")
        basis = resp.peaks_basis(rp)
        sub = (bool(settings.get("subtract", False)) if settings
               else self.chk_subtract.isChecked())
        noise = self.search_noise()
        token = self._token

        def work() -> dict:
            out: dict = {}
            b_, bl_, k_ = band, blank, k
            if tune:
                tu = resp.auto_tune(x, fs, rp, noise=noise, subtract=sub)
                out["tune"] = tu
                b_, bl_, k_ = tu.band, tu.blank_ms, tu.k
            out["res"] = resp.detect_breaths(x, fs, rp, band=b_, k_prominence=k_,
                                             blank_ms=bl_, noise=noise, subtract=sub)
            out["settings"] = (b_, bl_, k_)
            return out

        def done(box: dict) -> None:
            if token != self._token:          # a session was restored meanwhile
                return
            an = self.analysis
            if "tune" in box:
                tu = box["tune"]
                an.breathing_tuning = tu
                self._set_entries(tu.band, tu.blank_ms, tu.k)
            else:
                an.breathing_tuning = None
            b_, bl_, k_ = box["settings"]
            an.breathing_settings = {
                "band": [float(b_[0]), float(b_[1])],
                "blank_ms": [float(bl_[0]), float(bl_[1])], "k": float(k_),
                "subtract": sub, "tuned": "tune" in box or restored}
            self._noise_used = noise
            an.breathing_detected = box["res"]
            an.breathing = resp.apply_edits(box["res"], self.edits())
            an.breathing_basis = basis
            self.refresh()
            # LF / HF say where the breathing is: their status line and the PSD.
            host = self.win.figures
            host.analysis_ctrl.refresh_result_labels()
            if (an.results or {}).get("hrv_freq") is not None:
                host.plot_ctrl.plot_psd(an.results)
            self._notify_compare()

        def end() -> None:
            self._busy = False
            for b in (self.btn_run, self.btn_tune):
                b.setEnabled(True)
            if token != self._token:
                # Dropped: found again with the restored settings if shown.
                if self.win.tabs.currentWidget() is self:
                    QtCore.QTimer.singleShot(0, self.shown)
                return
            if self.lbl_status.text().startswith(("Looking", "Choosing")):   # failed
                self._set_status("Could not find the breaths (see the message).", warn=True)

        self.win.run_job("Breathing", work, progress=False, on_done=done, on_end=end)

    # ── export ────────────────────────────────────────────────────
    def zip_view(self) -> "_ZipView":
        """The tab's view as an export figure slot (ExportController.export_zip)."""
        return _ZipView(self.canvas)

    def export_csv(self) -> None:
        res = self.current()
        if res is None or not res.n:
            return
        path, _f = QtWidgets.QFileDialog.getSaveFileName(self, "Export the breaths",
                                                         "breaths.csv", "CSV (*.csv)")
        if path:
            self.write_csv(path)

    def write_csv(self, path: str) -> int:
        """One row per breath (recording time); the number written. The
        same rows as the Excel sheet "Breathing (experimental)"."""
        from ecg.io.breathing_export import breath_rows
        rows = breath_rows(self.current(), self.review(), self.t0())
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0]) if rows else ["breath"])
            w.writeheader()
            w.writerows(rows)
        self.win.set_status(f"{len(rows)} breaths written to {path}")
        return len(rows)

    def apply_palette(self, _p: Any = None) -> None:
        """A theme change: the warning colours (set inline) and the figure
        in the new colours. A message shown without breaths (a setting
        that is not a number…) stays, recoloured."""
        text, warn = self.lbl_status.text(), self._status_warn
        self.refresh()
        if self.current() is None and text:
            self._set_status(text, warn)
