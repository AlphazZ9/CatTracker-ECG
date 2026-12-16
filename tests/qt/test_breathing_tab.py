"""The Breathing tab in Qt (the Tk tab's tests): found on opening (auto-tuned)
once there are beats, its tiles and views, the flagged breaths and the annotations
(breaths added or removed, noise stretches), the zooms, Around events, the
CSV, the state on the tab bar, and what it gives Compare segments, the Group
table, the Report and the session."""
from __future__ import annotations

import csv
from types import SimpleNamespace

import numpy as np
import pytest
from PySide6 import QtCore, QtGui, QtWidgets

from ecg.app import breathing_view as bv
from ecg.app.freshness import NOT_COMPUTED, OUT_OF_DATE, UP_TO_DATE
from ecg.app.hover_layer import layer_for
from ecg.experimental import respiration as resp
from tests.experimental.test_respiration import FS, _trace

T0 = 100.0


@pytest.fixture
def make(qtbot):
    """make(x, pk): a window whose recording is the trace *x* with the R
    peaks *pk* (its first sample at 100 s), on the Breathing tab."""
    from ecg.qt.main_window import MainWindow

    def _make(x, pk, t0: float = T0):
        w = MainWindow()
        qtbot.addWidget(w)
        w.resize(1400, 900)
        rec = w.recording
        rec.signal.filepath = "f.smr"
        rec.signal.raw = x
        rec.signal.fs = FS
        rec.signal.time = None if x is None else t0 + np.arange(len(x)) / FS
        rec.detection.rpeaks_ok = pk
        return w
    return _make


def _found(qtbot, w, timeout=30000):
    qtbot.waitUntil(lambda: w.recording.analysis.breathing is not None and not w.breathing._busy,
                    timeout=timeout)
    return w.recording.analysis.breathing


def _ev(ax, x, button=1):
    return SimpleNamespace(inaxes=ax, xdata=x, button=button)


def test_found_on_opening_and_shown(make, qtbot, tmp_path):
    x, pk, t_b = _trace(dur=40.0)
    w = make(x, pk)
    br = w.breathing
    assert br.state() == NOT_COMPUTED
    w.tabs.setCurrentWidget(br)                    # opening the tab finds them
    res = _found(qtbot, w)
    assert abs(res.n - len(t_b)) <= 2
    assert w.recording.analysis.breathing_tuning is not None
    assert float(br.ent["k"].text()) == w.recording.analysis.breathing_tuning.k
    assert br.state() == UP_TO_DATE
    assert br.tiles["br_n"].value.text() == str(res.n)
    assert "Auto-tuned" in br.tuning_text()
    # one view at a time: the trace (ECG + activity), the rate, the distributions
    assert len(br.canvas.figure.axes) == 2
    br.show_view(bv.V_RATE)
    assert 1 <= len(br.canvas.figure.axes) <= 2 and br.nav_rate.isVisibleTo(br)
    br.show_view(bv.V_DIST)
    assert len(br.canvas.figure.axes) == 2 and not br.nav_trace.isVisibleTo(br)
    br.show_view(bv.V_TRACE)
    p = tmp_path / "b.csv"
    assert br.write_csv(str(p)) == res.n
    rows = list(csv.DictReader(open(p, encoding="utf-8")))
    assert float(rows[0]["t_peak_s"]) > T0
    assert rows[0]["breath_in_analysis"] == "yes" and rows[0]["interval_in_analysis"] == ""
    br.step(1.0)
    assert br._view == pytest.approx(10.0)
    # other peaks: out of date, on the tab bar too
    w.recording.detection.rpeaks_ok = pk[:-3]
    w.peaks_changed()
    assert br.state() == OUT_OF_DATE
    assert "earlier peaks" in br.lbl_status.text()
    assert "earlier peaks" in w.tabs.tabToolTip(w.tabs.indexOf(br))


def test_says_what_is_missing(make, qtbot):
    w = make(None, None)
    br = w.breathing
    br.run()
    assert "Open a recording" in br.lbl_status.text()
    x, _pk, _ = _trace(dur=5.0)
    w.recording.signal.raw = x
    w.recording.detection.rpeaks_ok = np.array([], dtype=int)
    br.run()
    assert "Detect the beats" in br.lbl_status.text()
    w.recording.detection.rpeaks_ok = np.array([100, 500])
    br.ent["k"].setText("x")
    br.run()
    assert "number" in br.lbl_status.text()


def test_the_doubts_are_shown_and_a_noise_stretch_settles_them(make, qtbot, tmp_path):
    x, pk, _t_b = _trace(dur=40.0)
    w = make(x, pk)
    br = w.breathing
    br.run()
    res = _found(qtbot, w)
    res.amplitude = np.asarray(res.amplitude, dtype=float).copy()
    res.amplitude[5] = 10 * float(np.median(res.amplitude))     # a flagged breath
    br.refresh()
    cands = resp.candidates(res)
    n_flag = len(cands)
    assert [c["kind"] for c in cands].count("burst") >= 1
    assert br.tiles["review"].value.text() == str(n_flag)
    assert br.check.isVisibleTo(br)
    br.goto_todo()
    c = br.cand()
    assert br._view == pytest.approx(max(0.0, (c["t"] + c["t_end"]) / 2 - 5.0), abs=0.01)
    burst = next(k for k in cands if k["kind"] == "burst")
    br.goto(0, cands.index(burst))
    br.set_annotate("Noise")
    assert br._noise and not br._edit and br._which == bv.V_TRACE
    ax = br.canvas.figure.axes[0]
    press = _ev(ax, T0 + burst["t"] - 0.02)
    br._on_press(press)
    br._on_motion(_ev(ax, T0 + burst["t_end"] + 0.02))
    br._on_release(_ev(ax, T0 + burst["t_end"] + 0.02))
    assert resp.noise_spans(w.recording.analysis.breathing_edits)
    assert br.tiles["br_n"].value.text() == str(res.n - 1)
    assert br.tiles["review"].value.text() == str(n_flag - 1)
    assert "1 in noise" in br.tiles["review"].note.text()
    assert "1 noise" in br.lbl_edits.text()
    br.write_csv(str(tmp_path / "b.csv"))
    rows = list(csv.DictReader(open(tmp_path / "b.csv", encoding="utf-8")))
    assert rows[burst["i"]]["large_burst"] == "in noise"
    assert rows[burst["i"]]["breath_in_analysis"] == "no"
    # a click on the noise stretch removes it; Undo brings it back
    mid = T0 + (burst["t"] + burst["t_end"]) / 2
    br._on_press(_ev(ax, mid))
    br._on_release(_ev(ax, mid))
    assert resp.noise_spans(w.recording.analysis.breathing_edits) == []
    br.undo_edit()
    assert resp.noise_spans(w.recording.analysis.breathing_edits)
    br.set_annotate("Off")
    assert not br._noise


def test_an_older_session_s_decisions_become_noise(make, qtbot):
    x, pk, _t_b = _trace(dur=40.0)
    w = make(x, pk)
    br = w.breathing
    br.run()
    res = _found(qtbot, w)
    res.amplitude = np.asarray(res.amplitude, dtype=float).copy()
    res.amplitude[5] = 10 * float(np.median(res.amplitude))
    burst = next(c for c in resp.candidates(res) if c["kind"] == "burst")
    w.recording.analysis.breathing_review = [{"kind": "burst", "t": burst["t"], "ok": False}]
    br.refresh()
    assert w.recording.analysis.breathing_review == []
    assert len(resp.noise_spans(w.recording.analysis.breathing_edits)) == 1
    assert br.tiles["br_n"].value.text() == str(res.n - 1)


def test_breaths_edited_on_the_trace_and_previewed(make, qtbot, tmp_path):
    x, pk, _t_b = _trace(dur=40.0)
    w = make(x, pk)
    br = w.breathing
    br.run()
    res = _found(qtbot, w)
    n0 = res.n
    t_peak = float(res.t_peak[4])
    ax = br.canvas.figure.axes[1]
    lay = layer_for(br.canvas)
    br._on_motion(_ev(ax, T0 + t_peak))
    assert not lay.shown                               # Annotate off: no preview
    br._on_press(_ev(ax, T0 + t_peak))
    assert w.recording.analysis.breathing.n == n0      # ... and no edit
    br.set_annotate("Breath")
    br._on_motion(_ev(ax, T0 + t_peak))
    assert lay.shown and lay._key[0] == "remove"
    assert "click: remove this breath" in [a.get_text() for a in lay._artists
                                          if hasattr(a, "get_text")]
    br._on_press(_ev(ax, T0 + t_peak))                 # a click on its dot removes it
    assert w.recording.analysis.breathing.n == n0 - 1
    assert br.tiles["br_n"].value.text() == str(n0 - 1)
    assert "1 removed" in br.lbl_edits.text() and br.btn_undo.isVisibleTo(br)
    br._on_press(_ev(ax, T0 + t_peak))                 # again: added back, by hand
    assert w.recording.analysis.breathing.n == n0
    assert w.recording.analysis.breathing.manual.sum() == 1
    br.set_annotate("Off")
    assert "detection found" in br.lbl_edits.text()
    # the edits apply again when the breaths are found anew
    br.run()
    qtbot.waitUntil(lambda: not br._busy, timeout=30000)
    assert w.recording.analysis.breathing.manual.sum() == 1
    br.write_csv(str(tmp_path / "b.csv"))
    rows = list(csv.DictReader(open(tmp_path / "b.csv", encoding="utf-8")))
    assert sum(r["added_by_user"] == "yes" for r in rows) == 1
    br.undo_edit()
    br.undo_edit()
    assert w.recording.analysis.breathing.n == n0 and not br.btn_undo.isVisibleTo(br)
    br._on_motion(_ev(None, None))
    assert not lay.shown


def test_rate_over_time_zooms_and_hides_the_median(make, qtbot):
    x, pk, _t_b = _trace(dur=200.0)
    w = make(x, pk)
    br = w.breathing
    br.run()
    res = _found(qtbot, w)
    br.show_view(bv.V_RATE)
    ax = br.canvas.figure.axes[0]
    assert ax.get_xlim() == pytest.approx((T0, T0 + res.env_t[-1]), abs=0.5)
    assert any(t.get_text().strip() == "median" for t in ax.texts)
    br.rate_zoom("2 min")                          # around the trace last seen (the start)
    assert br.canvas.figure.axes[0].get_xlim() == pytest.approx((100.0, 220.0), abs=0.5)
    br.rate_step(0.5)
    assert br.canvas.figure.axes[0].get_xlim() == pytest.approx((160.0, 280.0), abs=0.5)
    br._on_scroll(SimpleNamespace(xdata=220.0, button="up"))     # half the span, around it
    assert br.canvas.figure.axes[0].get_xlim() == pytest.approx((190.0, 250.0), abs=0.5)
    assert not any(b.isChecked() for b in br.seg_rate.buttons)
    for _ in range(4):
        br._on_scroll(SimpleNamespace(xdata=220.0, button="down"))
    assert br._rate_span is None and not br.rate_steps[0].isEnabled()
    br.chk_median.setChecked(False)
    assert not any(t.get_text().strip() == "median" for t in br.canvas.figure.axes[0].texts)
    # a click on the rate: the trace there; not with the toolbar's zoom on
    tb = br.canvas.toolbar
    tb.zoom()
    br._on_press(_ev(object(), 150.0))
    assert br._which == bv.V_RATE
    tb.zoom()
    br._on_press(_ev(object(), 150.0))
    assert br._which == bv.V_TRACE and br.nav_trace.isVisibleTo(br)


def test_the_trace_window_is_set_by_the_buttons_and_the_wheel(make, qtbot):
    x, pk, _t_b = _trace(dur=200.0)
    w = make(x, pk)
    br = w.breathing
    br.run()
    _found(qtbot, w)
    br._view = 50.0
    br.draw()
    assert [b.text() for b in br.seg_width.buttons if b.isChecked()] == ["10 s"]
    br.set_width(2.0)                              # the middle of the view stays
    assert br._view == pytest.approx(54.0)
    assert br.canvas.figure.axes[0].get_xlim() == pytest.approx((154.0, 156.0), abs=0.01)
    br.step(1.0)
    assert br._view == pytest.approx(56.0)
    br._on_scroll(SimpleNamespace(xdata=156.5, button="down"))
    assert br._width == pytest.approx(4.0) and br._view == pytest.approx(55.5)
    assert not any(b.isChecked() for b in br.seg_width.buttons)        # no button for 4 s
    for _ in range(10):
        br._on_scroll(SimpleNamespace(xdata=156.5, button="down"))
    assert br._width == pytest.approx(120.0)
    for _ in range(10):
        br._on_scroll(SimpleNamespace(xdata=156.5, button="up"))
    assert br._width == pytest.approx(1.0)
    assert "one window" in br.lbl_view.text()


def test_the_possible_breath_by_keyboard(make, qtbot):
    x, pk, t_b = _trace(dur=40.0, breath_hz=1.0, seed=7)
    x0, _p, _t = _trace(dur=40.0, breath_hz=1.0, seed=7, amp=0.0)
    weak = float(t_b[20])
    a, b = int((weak - 0.06) * FS), int((weak + 0.06) * FS)
    x[a:b] = x0[a:b] + 0.12 * (x[a:b] - x0[a:b])       # one burst too weak to be found
    w = make(x, pk)
    br = w.breathing
    br.chk_subtract.setChecked(False)                  # blanked: the weak burst stays a flagged breath
    br.run()
    res = _found(qtbot, w)
    n0 = res.n
    cands = resp.candidates(res)
    i = next(j for j, c in enumerate(cands) if c.get("maybe") is not None)
    br.goto(0, i)
    assert br.btn_maybe.isVisibleTo(br)
    w.tabs.setCurrentWidget(br)
    w._shortcut_breath()                               # A: add it
    assert w.recording.analysis.breathing.n == n0 + 1
    assert w.recording.analysis.breathing.manual.sum() == 1
    an = w.recording.analysis
    an.breathing.amplitude = np.asarray(an.breathing.amplitude, float).copy()
    an.breathing.amplitude[5] = 10 * float(np.median(an.breathing.amplitude))
    br.refresh()
    br.goto_todo()
    i0 = br._cand_i
    w._shortcut_pan(+1)                                # →: the next flagged breath
    assert br._cand_i == (i0 + 1) % len(resp.candidates(an.breathing))


def test_around_events_and_the_hr_swing_tile(make, qtbot, tmp_path):
    # 1 Hz breathing, 2 Hz for 20 s after each of three stimulations
    off, xs, pks, onsets = 0, [], [], []
    for i, (dur, hz) in enumerate([(40, 1.0), (20, 2.0), (40, 1.0), (20, 2.0), (40, 1.0),
                                   (20, 2.0), (40, 1.0)]):
        x, pk, _t = _trace(dur=float(dur), breath_hz=hz, seed=i)
        if hz == 2.0:
            onsets.append(off / FS)
        xs.append(x)
        pks.append(pk + off)
        off += len(x)
    w = make(np.concatenate(xs), np.concatenate(pks))
    w.recording.analysis.annotations = [{"t_start": T0 + o, "t_end": T0 + o + 20.0,
                                         "label": "STIM", "color": "#D62728"} for o in onsets]
    br = w.breathing
    br.run()
    _found(qtbot, w, 60000)
    qtbot.waitUntil(lambda: br.tiles["rsa_bpm"].value.text() != "—", timeout=5000)
    br.show_view(bv.V_EVT)
    assert br.nav_evt.isVisibleTo(br)
    assert [br.cb_evt.itemText(i) for i in range(br.cb_evt.count())] == ["All", "STIM"]
    br.ent_evt["pre"].setText("15")
    br.ent_evt["post"].setText("15")
    br.draw()
    fig = br.canvas.figure
    assert len(fig.axes) == 2
    assert "Breathing rate: 60 → 1" in fig.axes[0].get_title(loc="left")
    assert br.export_events_csv(str(tmp_path / "ev.csv")) == 3
    rows = list(csv.DictReader(open(tmp_path / "ev.csv", encoding="utf-8")))
    assert float(rows[0]["br_change"]) > 40 and rows[0]["label"] == "STIM"
    w.recording.analysis.annotations = []
    br.draw()
    assert not br.canvas.figure.axes[0].axison          # says why instead


def test_a_noise_stretch_finds_the_breaths_again_without_it(make, qtbot):
    x, pk, _t_b = _trace(dur=40.0)
    w = make(x, pk)
    br = w.breathing
    br.run()
    _found(qtbot, w)
    an = w.recording.analysis
    first = an.breathing_detected
    assert an.breathing_settings["subtract"] is True
    assert np.any((first.t_peak > 10.0) & (first.t_peak < 14.0))
    assert br.noise_at(10.0, 14.0)
    br.after_edit()
    qtbot.waitUntil(lambda: an.breathing_detected is not first and not br._busy, timeout=30000)
    again = an.breathing_detected
    assert not np.any((again.t_peak >= 10.0) & (again.t_peak <= 14.0))
    assert br._noise_used == [(10.0, 14.0)]


def test_the_work_is_saved_and_found_again_with_the_session(make, qtbot):
    """The settings, Subtract beat, the edits and the noise stretches go in
    the session (the Tk version lost the last two) and are used when the
    tab finds the breaths again."""
    from ecg.services.session_service import breathing_from_session, breathing_to_session
    x, pk, _t_b = _trace(dur=40.0)
    w = make(x, pk)
    br = w.breathing
    br.chk_subtract.setChecked(False)
    br.run()
    res = _found(qtbot, w)
    an = w.recording.analysis
    br.edit_at(float(res.t_peak[4]))
    br.noise_at(20.0, 22.0)
    saved = breathing_from_session({"breathing": breathing_to_session(an)})
    assert saved["settings"]["subtract"] is False
    assert {"op": "noise", "t_start": 20.0, "t_end": 22.0} in saved["edits"]
    assert any(e["op"] == "remove" for e in saved["edits"])
    # a new window, as on restore: the breaths found with them on opening
    w2 = make(x, pk)
    a2 = w2.recording.analysis
    a2.breathing_settings, a2.breathing_edits = saved["settings"], saved["edits"]
    w2.breathing.restored()
    w2.tabs.setCurrentWidget(w2.breathing)
    _found(qtbot, w2)
    assert a2.breathing_tuning is None and not w2.breathing.chk_subtract.isChecked()
    assert "from the saved session" in w2.breathing.tuning_text() or \
        "as typed" in w2.breathing.tuning_text()
    assert w2.breathing._noise_used == [(20.0, 22.0)]
    assert breathing_from_session({"breathing": "junk"}) == {}


def test_compare_group_and_report_read_the_breaths(make, qtbot):
    """Compare segments gains the Breathing rows and view once the breaths
    are found on the current peaks; the Group table and the Report line too."""
    from ecg.app.group_helpers import breathing_rows
    x, pk, _t_b = _trace(dur=60.0)
    w = make(x, pk)
    br = w.breathing
    br.run()
    _found(qtbot, w)
    cmp = w.compare
    segs = [{"label": "A", "t_lo": 0.0, "t_hi": 30.0}, {"label": "B", "t_lo": 30.0, "t_hi": 60.0}]
    assert cmp.add_breathing(segs)
    assert all(s["br_n"] > 0 and len(s["t_br"]) for s in segs)
    cmp.segs = segs
    assert any(k == "br_n" for k, _n, _u in cmp.metrics_now())
    rows = breathing_rows(w.figures)
    vals = {r.key: r.value for r in rows}
    assert vals.get("br_rate", 0) > 0 and vals.get("br_n", 0) > 0
    w.report.refresh() if w.recording.signal.filepath else None
    last = w.report.lines.rowCount() - 1
    assert w.report.lines.item(last, 1).text() == "Breathing (experimental)"
    assert "experimental: in the exports" in w.report.lines.item(last, 3).text()
    # on other peaks: none of it
    w.recording.detection.rpeaks_ok = pk[:-2]
    assert not cmp.add_breathing(segs) and "br_n" not in segs[0]
    assert breathing_rows(w.figures) == []


def test_a_wide_trace_is_drawn_from_min_and_max():
    t = np.arange(100_000) / 1000.0
    y = np.sin(t)
    y[54_321] = 9.0                       # a spike: kept
    tt, yy = bv._minmax(t, y, n=2000)
    assert len(yy) <= 2000 and yy.max() == 9.0 and yy.min() == pytest.approx(y.min(), abs=1e-6)
    assert np.all(np.diff(tt) >= 0)


def test_the_rate_median_leaves_the_excluded_intervals_out(monkeypatch):
    from matplotlib.figure import Figure
    t = np.concatenate([np.arange(0.0, 81.0, 1.0), 80.0 + np.arange(0.5, 20.0, 0.5)])
    n = len(t)
    res = resp.Breaths(t_peak=t, t_on=t - 0.05, t_off=t + 0.05, prominence=np.ones(n),
                       env_t=np.arange(0, 101.0, 0.01), envelope=np.zeros(10100),
                       smooth=np.zeros(10100), dominant_hz=1.5, amplitude=np.ones(n))
    i_ok = np.ones(n - 1, bool)
    i_ok[:80] = False
    monkeypatch.setattr(resp, "kept", lambda r, review: (np.ones(n, bool), i_ok, 80))
    fig = Figure()
    bv.draw_rate(fig, res, t0=0.0, review=[{"x": 1}])
    line = next(l for l in fig.axes[0].lines if l.get_linestyle() == "--")
    assert line.get_ydata()[0] == pytest.approx(120.0)


def test_only_the_annotations_are_drawn():
    from matplotlib.figure import Figure
    app = SimpleNamespace(
        analysis=SimpleNamespace(
            annotations=[{"t_start": 2.0, "t_end": 4.0, "label": "CNO", "color": "#1F77B4"}],
            noise_regions=[{"t_start": 5.0, "t_end": 6.0, "note": "cable"}]),
        signal=SimpleNamespace(markers={"keyboard": [1.0, 3.0, 7.0]}))
    ev = bv._events(app)
    assert set(ev) == {"ann"}
    ax = Figure().add_subplot()
    assert bv._draw_events(ax, ev, 0.0, 10.0) == 1
    assert [t.get_text().strip() for t in ax.texts] == ["CNO"]


# ── review fixes ─────────────────────────────────────────────────────────
def test_undo_brings_back_a_breath_added_then_clicked_away(make, qtbot):
    """A breath you added, then removed by a click: Undo puts it back, and
    does not take away another annotation."""
    x, pk, _t_b = _trace(dur=40.0)
    w = make(x, pk)
    br = w.breathing
    br.run()
    res = _found(qtbot, w)
    an = w.recording.analysis
    gap = float((res.t_peak[3] + res.t_peak[4]) / 2)   # between two breaths
    br.edit_at(gap)
    assert [e["op"] for e in an.breathing_edits] == ["add"]
    added_t = an.breathing_edits[0]["t"]
    assert br.noise_at(20.0, 22.0)
    br.after_edit(redraw=False)
    on = an.breathing.t_peak[an.breathing.manual.astype(bool)]
    br.edit_at(float(on[0]))                          # click the added breath: removed
    assert [e["op"] for e in an.breathing_edits] == ["noise"]
    br.undo_edit()
    assert sorted(e["op"] for e in an.breathing_edits) == ["add", "noise"]
    assert any(e.get("t") == added_t for e in an.breathing_edits)


def test_a_noise_stretch_keeps_the_settings_the_breaths_were_found_with(make, qtbot):
    """Values typed without Find breaths are not used when a noise stretch
    makes the tab find the breaths again."""
    x, pk, _t_b = _trace(dur=40.0)
    w = make(x, pk)
    br = w.breathing
    br.run()
    _found(qtbot, w)
    an = w.recording.analysis
    k0, first = an.breathing_settings["k"], an.breathing_detected
    br.ent["k"].setText(f"{k0 * 4:g}")                # typed, not applied
    br.chk_subtract.setChecked(False)
    assert br.noise_at(10.0, 14.0)
    br.after_edit()
    qtbot.waitUntil(lambda: an.breathing_detected is not first and not br._busy, timeout=30000)
    assert an.breathing_settings["k"] == k0
    assert an.breathing_settings["subtract"] is True


def test_a_search_running_when_a_session_is_restored_is_dropped(make, qtbot):
    """The restored settings win over a search started before the restore."""
    x, pk, _t_b = _trace(dur=40.0)
    w = make(x, pk)
    br = w.breathing
    br.run()                                          # still running...
    assert br._busy
    an = w.recording.analysis
    restored = {"band": [100.0, 600.0], "blank_ms": [15.0, 35.0], "k": 0.7,
                "subtract": False, "tuned": False}
    an.breathing_settings = dict(restored)            # ...when a session comes back
    br.restored()
    qtbot.waitUntil(lambda: not br._busy, timeout=30000)
    assert an.breathing is None                       # the old search's breaths: dropped
    assert an.breathing_settings == restored


def test_the_report_line_has_no_nan_rate(make, qtbot):
    x, pk, _t_b = _trace(dur=40.0)
    w = make(x, pk)
    br = w.breathing
    br.run()
    _found(qtbot, w)
    br.noise_at(0.0, 40.0)                            # every breath in noise
    br.after_edit(redraw=False)
    br._refind_timer.stop()
    w.report.refresh()
    last = w.report.lines.rowCount() - 1
    assert "nan" not in w.report.lines.item(last, 3).text()


def test_a_is_left_to_the_other_tabs(make, qtbot):
    """The A shortcut belongs to the Breathing tab, not to the whole window."""
    w = make(None, None)
    keys = [s for s in w.findChildren(QtGui.QShortcut) if s.key().toString() == "A"]
    mine = [s for s in keys if s.parent() is w.breathing]
    assert mine and all(s.parent() is not w for s in keys)
    assert mine[0].context() == QtCore.Qt.ShortcutContext.WidgetWithChildrenShortcut


def test_the_warning_colours_follow_the_theme(make, qtbot):
    from ecg.qt import theme
    w = make(None, None)
    br = w.breathing
    br._set_status("something is wrong", warn=True)
    app = QtWidgets.QApplication.instance()
    try:
        p = theme.apply(app, theme.DARK.name, 1.0)
        br.apply_palette(p)
        assert p.ORANGE.lower() in br.lbl_status.styleSheet().lower()
    finally:
        theme.apply(app, theme.LIGHT.name, 1.0)
