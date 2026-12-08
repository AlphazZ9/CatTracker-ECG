"""Review artifacts in Qt: the candidates of detect_rr_artifacts with the
Tk review's parameters, and the decisions applied as in Tk."""
from pathlib import Path

import numpy as np
import pytest

from ecg.core import analysis
from ecg.core.detection import (apply_artifact_decisions, detect_rr_artifacts,
                                missed_beat_candidates)
from ecg.qt.dialogs import artifact_review as ar
from ecg.qt.main_window import MainWindow

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "tests" / "fixtures" / "synthetic_mouse_ecg.mat"

pytestmark = pytest.mark.skipif(not analysis.NK_AVAILABLE, reason="neurokit2 not installed")


def test_review_removes_the_chosen_beats(qtbot, monkeypatch):
    w = MainWindow()
    qtbot.addWidget(w)
    w.open_path(str(FIXTURE), check_session=False)
    w.detection.detect()
    qtbot.waitUntil(lambda: w.recording.detection.rpeaks_ok is not None, timeout=60000)
    rec = w.recording
    rp = rec.detection.rpeaks_ok.copy()
    # an extra peak 20 ms after a real one: a duplicate candidate
    extra = int(rp[200] + 0.02 * rec.signal.fs)
    rp = np.sort(np.append(rp, extra))
    rec.detection.rpeaks_ok = rp.copy()
    _lo, hi = w.figures.analysis_ctrl.hrv_rr_bounds()
    ref = detect_rr_artifacts(rp, rec.signal.fs, rr_min_ms=float(w.settings.sp_minrr.value()),
                              rr_max_ms=hi, window_beats=11, dev_threshold=0.20,
                              signal=rec.signal.filtered)
    assert ref
    seen = {}

    def fake_exec(self):
        seen["n"] = len(self.candidates)
        self._set_all("remove")
        return True
    monkeypatch.setattr(ar.ArtifactReviewDialog, "exec", fake_exec)
    w.detection.btn_review.click()
    qtbot.waitUntil(lambda: rec.analysis.artifact_candidates is not None
                    and len(rec.analysis.artifact_candidates) > 0, timeout=60000)
    flagged = {int(c["sample"]) for c in ref}
    missed = [c for c in missed_beat_candidates(rp, rec.signal.filtered, rec.signal.fs,
                                                window_beats=11)
              if int(c["sample"]) not in flagged]
    assert seen["n"] == len(ref) + len(missed)
    expected, _report = apply_artifact_decisions(
        rp, [dict(c, decision="remove") for c in ref], fs=rec.signal.fs)
    expected = np.unique(np.r_[expected, [int(c["sample"]) for c in missed]]).astype(int)
    np.testing.assert_array_equal(rec.detection.rpeaks_ok, expected)
    assert rec.analysis.artifact_report is not None
    w.jobs.cancel_all()
    w.jobs.wait(5000)


def test_review_adds_a_missed_beat_like_a_hand_placed_one(qtbot, monkeypatch):
    w = MainWindow()
    qtbot.addWidget(w)
    w.open_path(str(FIXTURE), check_session=False)
    w.detection.detect()
    qtbot.waitUntil(lambda: w.recording.detection.rpeaks_ok is not None, timeout=60000)
    rec = w.recording
    rp = rec.detection.rpeaks_ok.copy()
    gone = int(rp[300])
    rec.detection.rpeaks_ok = np.delete(rp, 300)        # the detector missed it
    seen = {}

    def fake_exec(self):
        kinds = {c["type"] for c in self.candidates}
        seen["missed"] = [c for c in self.candidates if c["type"] == "missed"]
        row = next(i for i, c in enumerate(self.candidates) if c["type"] == "missed")
        cb = self.table.cellWidget(row, 6)
        seen["items"] = [cb.itemText(i) for i in range(cb.count())]
        for i, c in enumerate(self.candidates):     # only the missed beat is acted on
            self.table.cellWidget(i, 6).setCurrentIndex(0 if c["type"] == "missed" else 1)
        seen["kinds"] = kinds
        return True
    monkeypatch.setattr(ar.ArtifactReviewDialog, "exec", fake_exec)
    w.detection.btn_review.click()
    qtbot.waitUntil(lambda: "missed" in seen.get("kinds", ()), timeout=60000)
    qtbot.waitUntil(lambda: rec.analysis.artifact_candidates is not None, timeout=10000)
    assert seen["items"] == ["Add beat", "Skip"]
    added = [int(c["sample"]) for c in seen["missed"]]
    assert any(abs(a - gone) <= 0.015 * rec.signal.fs for a in added)
    for a in added:
        assert a in rec.detection.rpeaks_ok and a in rec.detection.manual_added
    assert "missed beat(s) added" in w.statusBar().currentMessage()
    w.jobs.cancel_all()
    w.jobs.wait(5000)
