"""Compare segments in Qt: the default two halves, the Tk tab's checks,
and the statistics of each segment as compute_segment_stats gives them
with the analysis's RR bounds, breaks and bands (the Tk worker's call)."""
from pathlib import Path

import pytest

from ecg.core import analysis
from ecg.core.analysis import compute_segment_stats
from ecg.core.segment_plan import PAIRWISE
from ecg.io.segment_export import comparison_tsv
from ecg.qt.main_window import MainWindow
from tests.regression import golden

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "tests" / "fixtures" / "synthetic_mouse_ecg.mat"

pytestmark = pytest.mark.skipif(not analysis.NK_AVAILABLE, reason="neurokit2 not installed")


@pytest.fixture
def window(qtbot):
    w = MainWindow()
    qtbot.addWidget(w)
    w.resize(1400, 900)
    w.show()
    w.open_path(str(FIXTURE), check_session=False)
    w.detection.detect()
    qtbot.waitUntil(lambda: w.recording.detection.rpeaks_ok is not None, timeout=60000)
    yield w
    w.jobs.cancel_all()
    w.jobs.wait(5000)


def _same(a: dict, b: dict) -> None:
    # compare_segments adds the block summary (n_blocks, hr_block_*) to the
    # segments it compares, in Qt as in Tk.
    assert set(b) <= set(a)
    ref = golden.flatten({"seg": b})
    new = golden.flatten({"seg": {k: a[k] for k in b}})
    assert golden.compare(ref, new, rtol=0.0, atol=0.0) == []

def test_default_rows_are_the_two_halves(window):
    rows = window.compare.read_rows()
    dur = len(window.recording.signal.filtered) / window.recording.signal.fs
    assert rows == [("Segment A", 0.0, float(int(dur / 2))),
                    ("Segment B", float(int(dur / 2)), float(int(dur)))]


def test_bad_rows_are_refused(window):
    t = window.compare
    t.set_rows([("A", 10.0, 5.0)])
    t.run()
    assert "start ≥ end" in t.lbl_status.text()
    t.set_rows([("A", 0.0, 1e6)])
    t.run()
    assert "outside recording" in t.lbl_status.text()


def test_compare_gives_compute_segment_stats(qtbot, window):
    t = window.compare
    window.settings.sp_maxrr.setValue(300.0)
    t.set_rows([("Pre", 0.0, 50.0), ("Mid", 50.0, 100.0), ("Post", 100.0, 150.0)])
    t.run()
    qtbot.waitUntil(lambda: bool(t.segs), timeout=60000)
    rec, ctl = window.recording, window.figures.analysis_ctrl
    vlf, lf, hf = ctl.get_freq_bands()
    lo, hi = ctl.hrv_rr_bounds()
    assert hi == 300.0
    for seg, (lbl, a, b) in zip(t.segs, t.read_rows()):
        ref = compute_segment_stats(rec.signal.filtered, rec.detection.rpeaks_ok, rec.signal.fs,
                                    a, b, lbl, lf_band=lf, hf_band=hf, vlf_band=vlf,
                                    rr_min_ms=lo, rr_max_ms=hi,
                                    breaks=ctl.hrv_breaks(rec.detection.rpeaks_ok),
                                    block_s=t.sp_block.value())
        _same(seg, ref)
    res = rec.analysis.last_comparison
    assert res is not None and res.comps == [None, 0, 0]
    assert t.table.rowCount() > 20 and comparison_tsv(res)
    # The main measure heads the results: Δ HR of each comparison, bpm and %.
    from ecg.core.analysis import delta_hr
    d_bpm, d_pct = delta_hr(t.segs[0], t.segs[1])
    text = t.lbl_dhr.text()
    assert f"{d_bpm:+.1f} bpm" in text and f"{d_pct:+.1f} %" in text
    assert "Δ HR Mid vs Pre" in text and text.count("Δ HR") == 2
    assert "mean HR" in text                                # one quiet line per comparison
    # The block statistics, short, under the table (Tom ECG 6.5.0).
    blocks = t.lbl_blocks.text()
    assert "s block means" in blocks and "Mid vs Pre p" in blocks and "Post vs Pre" in blocks
    assert "Mann-Whitney" in t.help_stats.toolTip()         # the long note behind the "?"
    assert "not independent" not in text
    # pairwise: each against the previous one, without recomputing the segments
    segs = t.segs
    t._ref_picked(list(t._ref_opts.values()).index(PAIRWISE))
    assert t.segs is segs and rec.analysis.last_comparison.comps == [None, 0, 1]
    t.cb_view.setCurrentIndex(t.cb_view.findData("hr"))       # HR tachograms draw
    assert t.plot.figure.axes[0].get_ylabel() == "HR (bpm)"
    t.cb_view.setCurrentIndex(t.cb_view.findData("poincare"))  # Poincaré draws
    window.detection.apply_threshold()            # new peaks: results dropped
    assert not t.segs and rec.analysis.last_comparison is None


def test_compare_measures_the_intervals_first_and_the_exports_carry_it(qtbot, window):
    """Tom ECG 6.5.0: Compare measures the intervals itself when they are
    not measured, each segment then has its median PR / QRS and wave
    amplitudes, and the main exports include the comparison while it is
    current (it was never written: export_controller looked for
    _current_comparison, absent in Qt)."""
    window.analyze()
    qtbot.waitUntil(lambda: window.analyses_done, timeout=120000)
    rec, t = window.recording, window.compare
    assert "QRS_ms" not in rec.analysis.results["intervals"].columns   # not measured
    t.set_rows([("Pre", 0.0, 70.0), ("Post", 70.0, 140.0)])
    t.run()
    qtbot.waitUntil(lambda: bool(t.segs), timeout=180000)
    ivl = rec.analysis.results.get("intervals")
    assert ivl is not None and "PR_ms" in ivl.columns
    names = [m[0] for m in t.metrics_now()]
    assert "pr_median" in names and "qrs_median" in names and "r_amp" in names
    # T amplitude only while QT is reported (the suite reports it).
    from ecg.core import models
    assert ("t_amp" in names) is models.QT_REPORTED
    assert all(s["pr_median"] > 0 for s in t.segs)
    res = rec.analysis.last_comparison
    assert window.figures._current_comparison() is res
    # New intervals: the run no longer matches them, the exports leave it out.
    rec.analysis.results["intervals"] = ivl.copy()
    assert window.figures._current_comparison() is None


def test_segments_move_and_take_their_colours(qtbot, window):
    """Tom ECG 6.5.0: ▲ / ▼ move a segment, the comparison shown follows
    without recomputing (the reference stays the reference); a segment's
    colour is chosen per row, kept when it moves and in the session."""
    from ecg.app.compare_helpers import segment_color
    t = window.compare
    t.set_rows([("Pre", 0.0, 50.0), ("Stim", 50.0, 100.0), ("Post", 100.0, 150.0)])
    t.set_row_color(2, "#123456")
    t.run()
    qtbot.waitUntil(lambda: bool(t.segs), timeout=60000)
    pre, stim, post = t.segs
    assert t.shown_colors() == [segment_color(0), segment_color(1), "#123456"]
    t.move_row(2, -1)                             # Post before Stim
    assert [r[0] for r in t.read_rows()] == ["Pre", "Post", "Stim"]
    assert t.segs[0] is pre and t.segs[1] is post and t.segs[2] is stim
    assert t.shown_colors()[1] == "#123456" and t.row_colors()[1] == "#123456"
    res = window.recording.analysis.last_comparison
    assert res.segs is t.segs and res.comps == [None, 0, 0] and res.colors[1] == "#123456"
    assert window.recording.analysis.last_comparison_run["rows"][1][0] == "Post"
    t.move_row(1, -1)                             # Post first: Pre stays the reference
    assert t.segs[0] is post and t.ref == 1 and t.comps == [1, None, 1]
    snap = t.setup_snapshot()
    assert snap["colors"][0] == "#123456"
    t.set_rows([("X", 0.0, 1.0)])
    t.restore_setup(snap)
    assert t.row_colors()[0] == "#123456" and t.read_rows()[0][0] == "Post"


def test_stim_from_an_annotation_is_remembered_by_the_configuration(qtbot, window,
                                                                     tmp_path, monkeypatch):
    """Tom ECG 6.5.0: Stim from lists the annotations (added after the tab
    was filled too); a configuration saved after such a pick finds the stim
    the same way in the next recording, ready for Apply."""
    from ecg.core import segment_plan
    monkeypatch.setattr(segment_plan, "TEMPLATES_PATH", tmp_path / "configs.json")
    t = window.compare
    t.cfg_refresh()
    anns = window.recording.analysis.annotations
    anns.append({"t_start": 60.0, "t_end": 61.0, "label": "Stim", "color": "#ff0000"})
    window.detection.annotations_changed()
    texts = [t.cb_marker.itemText(i) for i in range(t.cb_marker.count())]
    assert t.cb_marker.isVisibleTo(t) and any("Annotation" in x and "60.0" in x for x in texts)
    t.cb_marker.setCurrentIndex(next(i for i, x in enumerate(texts) if "Annotation" in x))
    t._marker_picked(t.cb_marker.currentIndex())
    assert t.stim_value() == 60.0
    t.set_rows([("Pre", 30.0, 60.0), ("Post", 60.0, 90.0)])
    t.cfg_save("opto")
    cfg = t._cfgs["opto"]
    assert cfg.stim is not None and cfg.stim.kind == "annotation"
    # The next recording: its own Stim annotation, at another time.
    anns[:] = [{"t_start": 80.0, "t_end": 81.0, "label": "Stim", "color": "#ff0000"}]
    t.ed_stim.clear()
    t.cb_cfg.setCurrentText("opto")
    t._cfg_picked()
    assert t.stim_value() == 80.0
    t.cfg_apply()
    assert t.read_rows() == [("Pre", 50.0, 80.0), ("Post", 80.0, 110.0)]
    # Without it, Apply says what is missing.
    anns.clear()
    t.ed_stim.clear()
    t.cfg_apply()
    assert "Not in this recording" in t.lbl_cfg.text()
