"""The Qt window: the eight tabs in the Tk order, and Detect peaks / the
threshold giving exactly the app's peaks (the reference outputs)."""
from pathlib import Path

import numpy as np
import pytest

from ecg.core import analysis
from ecg.core.detection import apply_threshold
from ecg.qt.main_window import MainWindow
from ecg.app.tab_keys import TAB_ORDER
from tests.regression import golden

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "tests" / "fixtures" / "synthetic_mouse_ecg.mat"

pytestmark = pytest.mark.skipif(not analysis.NK_AVAILABLE, reason="neurokit2 not installed")


@pytest.fixture
def window(qtbot):
    w = MainWindow()
    qtbot.addWidget(w)
    yield w
    w.jobs.cancel_all()
    w.jobs.wait(5000)


def _detect(qtbot, w):
    w.open_path(str(FIXTURE))
    w.detection.detect()
    qtbot.waitUntil(lambda: w.recording.detection.rpeaks_ok is not None, timeout=60000)


def test_tabs_are_those_of_the_tk_interface(window):
    shown = [window.tabs.tabText(i).replace("&&", "&") for i in range(window.tabs.count())]
    assert shown == list(TAB_ORDER)


def test_detect_peaks_gives_the_reference_peaks(qtbot, window):
    _detect(qtbot, window)
    ref, _ = golden.load(ROOT / "tests" / "regression" / "reference", "synthetic_mouse_ecg")
    d = window.recording.detection
    # The Qt Method box starts on SG + Derivative, no filtering: the
    # reference's "sg_derivative" scenario.
    assert np.array_equal(d.rpeaks_ok, ref["detect/sg_derivative/rpeaks_ok"])
    assert np.array_equal(d.all_candidates, ref["detect/sg_derivative/all_cands"])
    assert not window.recording.signal.raw.flags.writeable


def test_threshold_change_rebuilds_the_peaks_as_the_app_does(qtbot, window):
    _detect(qtbot, window)
    s, d = window.recording.signal, window.recording.detection
    window.detection.sp_thr.setValue(0.9)
    qtbot.waitUntil(lambda: abs(d.thresh_amp - apply_threshold(
        s.filtered, d.all_candidates, d.all_prominences, 0.9, fs=s.fs)[2]) < 1e-12, timeout=3000)
    expected, rejected, _ = apply_threshold(s.filtered, d.all_candidates, d.all_prominences,
                                            0.9, fs=s.fs)
    assert np.array_equal(d.rpeaks_ok, expected) and np.array_equal(d.rpeaks_rej, rejected)
    assert window.detection.sl_thr.value() == 90


def test_a_result_for_another_recording_is_discarded(qtbot, window):
    window.open_path(str(FIXTURE))
    window.detection.detect()
    window.open_path(str(FIXTURE))                 # a new recording while it runs
    window.jobs.wait(60000)
    qtbot.wait(100)
    assert window.recording.detection.rpeaks_ok is None


def test_check_agreement_counts_and_circles_the_unconfirmed_beats(qtbot, window, monkeypatch):
    from ecg.core import ml_detector
    from ecg.qt.dialogs import agreement_dialog
    from ecg.services.agreement_service import method_agreement
    monkeypatch.setattr(ml_detector.MLPeakModel, "load",
                        staticmethod(lambda: (_ for _ in ()).throw(ml_detector.NoModelError())))
    _detect(qtbot, window)
    s, d = window.recording.signal, window.recording.detection
    det = window.detection
    assert det.btn_agreement.isEnabled()
    det.check_agreement()
    qtbot.waitUntil(lambda: d.agreement_pct is not None, timeout=60000)
    from ecg.core.models import MouseECG
    host = window.figures
    min_rr = host._safe_float(host.ent_minrr, MouseECG.MIN_RR_MS)
    expected = method_agreement(s.filtered, s.fs, d.rpeaks_ok, min_rr,
                                det.cb_method.currentText().lower())
    assert expected["ok"] and "SG+Derivative (already the active method)" in expected["methods_skipped"]
    assert np.array_equal(d.agreement_disagree_samples, expected["disagree_samples"])
    dlg = det.agreement_dialog
    assert isinstance(dlg, agreement_dialog.AgreementDialog)
    assert [b.value() for b in dlg.bars] == expected["histogram"][::-1]
    x, _y = det.plot.unconfirmed.getData()
    assert np.allclose(x, expected["disagree_samples"] / s.fs)
    if dlg.times:
        dlg.jump_to(dlg.times[0])
        t0, t1 = det.plot.window()
        assert t0 <= dlg.times[0] <= t1
    # A new detection drops the check.
    det.detect()
    qtbot.waitUntil(lambda: d.agreement_pct is None, timeout=60000)
    assert len(det.plot.unconfirmed.getData()[0]) == 0


def test_rr_hr_strip(qtbot, window):
    _detect(qtbot, window)
    s, d = window.recording.signal, window.recording.detection
    det = window.detection
    # Off at first: the heart rate has its own card under the trace.
    assert not det.btn_strip.isChecked() and not det.plot.strip[0].isVisible()
    det.btn_strip.setChecked(True)
    assert window.figures.ui.rrhr_strip_visible and det.plot.strip[0].isVisible() is not False
    assert det.btn_strip.text() == "RR · HR" and len(det.plot.strip) == 2
    x, y = det.plot.rr_curve.getOriginalDataset()     # getData: clipped to the view
    assert np.allclose(y, np.diff(d.rpeaks_ok) / s.fs * 1000.0)
    assert np.allclose(x, d.rpeaks_ok[1:] / s.fs)
    det.btn_strip.setChecked(False)
    assert not window.figures.ui.rrhr_strip_visible
    assert all(not p.isVisible() for p in det.plot.strip)


def test_analysis_window(qtbot, window):
    _detect(qtbot, window)
    det, rec = window.detection, window.recording
    a, d, fs = rec.analysis, rec.detection, rec.signal.fs
    det.ed_win0.setText("20")
    det.ed_win1.setText("80")
    det.apply_analysis_window()
    assert (a.t_start, a.t_end) == (20.0, 80.0)
    n = int(((d.rpeaks_ok / fs >= 20) & (d.rpeaks_ok / fs <= 80)).sum())
    assert det.lbl_window.text().startswith(f"✓  {n} peaks  ·  20.0 s → 80.0 s")
    p = window.analysis_params()
    assert (p["analysis_t_start"], p["analysis_t_end"]) == (20.0, 80.0)
    assert len(window.figures._windowed_peaks()) == n
    det.ed_win0.setText("90")                        # start after end: refused
    det.apply_analysis_window()
    assert a.t_start == 20.0 and "less than" in window.statusBar().currentMessage()
    det.reset_analysis_window()
    assert (a.t_start, a.t_end) == (0.0, 0.0) and det.ed_win0.text() == ""
    det.ed_win0.setText("10")
    det.apply_analysis_window()
    det.detect()                                     # Detect peaks: the full signal again
    qtbot.waitUntil(lambda: a.t_start == 0.0, timeout=60000)


def test_quality_panel_says_noise_artifacts_and_missed_beats(qtbot, window):
    """The panel follows the peaks (ecg.core.quality.signal_quality): its
    values, and a list of places that shows each one on the trace."""
    from ecg.core.quality import ARTIFACT, signal_quality
    _detect(qtbot, window)
    det, rec = window.detection, window.recording
    s, d = rec.signal, rec.detection
    q = signal_quality(s.filtered, d.rpeaks_ok, s.fs, rec.analysis.noise_regions)
    vals = window.figures._quality_vals
    assert d.sig_quality == q
    assert vals["sq_noise"].text() == f"{q.noise_pct:.1f} %"
    assert vals["sq_n_artifacts"].text() == str(q.n_artifacts)
    assert vals["sq_missed"].text() == str(q.n_missed)
    assert vals["sq_agree"].text() == "—"
    assert det.list_places.count() == len(q.places)
    assert len(det.plot._places) == q.n_artifacts
    assert det.lbl_places.text().startswith("Places to check")
    # A place clicked: centred on the trace, the width kept.
    from ecg.core.quality import Place
    det._places_of = None
    fake = type(q)(q.noise_pct, 0.5, q.coverage, (Place(50.0, 50.2, ARTIFACT),))
    det._fill_places(fake)
    w0, w1 = det.plot.window()
    det.list_places.setCurrentRow(0)
    t0, t1 = det.plot.window()
    assert abs((t0 + t1) / 2 - 50.1) < 0.05 and abs((t1 - t0) - (w1 - w0)) < 1e-6
    assert len(det.plot._places) == 1


def test_heart_rate_says_median_in_view_and_recording_mean(qtbot, window):
    _detect(qtbot, window)
    d = window.detection
    assert d.lbl_hr_range.text().startswith("median in view")
    assert d.lbl_hr_whole.text().startswith("Recording mean")
    assert d.lbl_to_check.text().startswith("Flagged beats")


def test_peaks_are_edited_from_the_keyboard_at_the_view_centre(qtbot, window):
    """Delete toggles the exclusion of the centred peak, Insert adds one,
    Ctrl+Z undoes (WCAG 2.1.1); the quality follows the peaks."""
    _detect(qtbot, window)
    d, det = window.detection, window.recording.detection
    window.tabs.setCurrentWidget(d)
    d.center_on(float(det.rpeaks_ok[10]) / window.recording.signal.fs)
    n_excl = len(det.manual_excluded)
    d.key_edit("left")
    assert len(det.manual_excluded) == n_excl + 1
    d.key_edit("left")                                   # restored
    assert len(det.manual_excluded) == n_excl
    d.undo()
    assert len(det.manual_excluded) == n_excl + 1
    assert d.lbl_quality.text().startswith("Noise ")


def test_missing_samples_become_noisy_regions_in_the_window(qtbot, window, tmp_path):
    """A file with NaN samples: opened, the gap is an automatic noisy region
    and the status says so; detected, its peaks are found around the gap."""
    import scipy.io

    from ecg.core.gaps import GAP_NOTE
    from tests.core.synthetic_trains import train

    x = train(600.0, seed=41, noise=0.05, wander=0.1, duration_s=30.0)
    x[int(10 * 2000): int(11 * 2000)] = np.nan
    path = tmp_path / "gaps.mat"
    scipy.io.savemat(path, {"ECG": x, "fs": 2000.0})
    window.open_path(str(path), check_session=False)
    qtbot.waitUntil(lambda: window.recording.signal.raw is not None, timeout=30000)
    regions = window.recording.analysis.noise_regions
    assert [(r["t_start"], r["t_end"], r["note"], r["auto"]) for r in regions] == \
        [(9.95, 11.05, GAP_NOTE, True)]
    assert "Missing samples marked as noise" in window.statusBar().toolTip()
    assert window.detection.btn_noise.text() == "Noisy regions (1)"
    window.detection.detect()
    qtbot.waitUntil(lambda: window.recording.detection.rpeaks_ok is not None, timeout=60000)
    peaks = window.recording.detection.rpeaks_ok
    assert len(peaks) > 250
    assert not ((peaks >= 10 * 2000) & (peaks < 11 * 2000)).any()
    assert len(window.recording.analysis.noise_regions) == 1      # not doubled
