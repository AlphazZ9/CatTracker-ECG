"""Analyze all computes every module in the background (ecg.qt.analyze_all):
core -> epochs -> autonomic -> intervals -> events -> breathing, with Stop,
the steps left out in Settings, and the tab shown unchanged."""
from pathlib import Path

import pytest

from ecg.app.freshness import UP_TO_DATE
from ecg.core import analysis
from ecg.io import analyze_all_prefs
from ecg.qt.main_window import MainWindow

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "tests" / "fixtures" / "synthetic_mouse_ecg.mat"

pytestmark = pytest.mark.skipif(not analysis.NK_AVAILABLE, reason="neurokit2 not installed")
MODULES = ("core", "frequency", "nonlinear", "epochs", "autonomic", "intervals", "events")


@pytest.fixture
def window(qtbot, tmp_path, monkeypatch):
    monkeypatch.setattr(analyze_all_prefs, "PREFS_PATH", tmp_path / "aa.json")
    w = MainWindow()
    qtbot.addWidget(w)
    w.open_path(str(FIXTURE), check_session=False)
    w.detection.detect()
    qtbot.waitUntil(lambda: w.recording.detection.rpeaks_ok is not None, timeout=60000)
    qtbot.waitUntil(lambda: not w._active, timeout=30000)
    yield w
    w.jobs.cancel_all()
    w.jobs.wait(5000)


def _status(w) -> str:
    """The whole status message (the tooltip holds it when the bar shows it cut)."""
    bar = w.statusBar()
    return bar.toolTip() or bar.currentMessage()


def _states(w):
    fresh = w.figures.freshness
    return {m: fresh.status(m).state for m in MODULES}


def test_analyze_all_computes_every_module_and_keeps_the_tab(qtbot, window):
    tab = window.tabs.currentIndex()
    window.btn_analyze.click()
    assert window.btn_analyze.text() == "Stop" and window.btn_analyze.isEnabled()
    qtbot.waitUntil(lambda: not window.analyze_all_running(), timeout=300000)
    assert _states(window) == {m: UP_TO_DATE for m in MODULES}
    assert window.breathing.state() == UP_TO_DATE
    assert window.tabs.currentIndex() == tab
    assert window.btn_analyze.text() == "Analyze all"
    assert _status(window).startswith("Analyze all done: 6/6 up to date")
    # Again: every step is up to date already, only the core analysis runs.
    window.btn_analyze.click()
    qtbot.waitUntil(lambda: not window.analyze_all_running(), timeout=120000)
    assert set(window._analyze_all.outcome.values()) == {"done", "skipped"}
    assert window._analyze_all.outcome["breathing"] == "skipped"


def test_stop_ends_the_chain_after_the_step_under_way(qtbot, window):
    window.btn_analyze.click()
    window.btn_analyze.click()                     # Stop
    qtbot.waitUntil(lambda: not window.analyze_all_running(), timeout=120000)
    chain = window._analyze_all
    assert chain.outcome == {"core": "done"}
    assert "Analyze all stopped" in _status(window)
    assert "not run: Epochs" in _status(window)
    assert window.figures.freshness.status("core").state == UP_TO_DATE
    assert window.btn_analyze.text() == "Analyze all"


def test_steps_left_out_in_settings(qtbot, window):
    analyze_all_prefs.save({"intervals": False, "breathing": False})
    window.btn_analyze.click()
    qtbot.waitUntil(lambda: not window.analyze_all_running(), timeout=300000)
    chain = window._analyze_all
    assert [s.key for s in chain.steps] == ["core", "epochs", "autonomic", "events"]
    assert window.figures.freshness.status("intervals").state != UP_TO_DATE
    assert "left out: Intervals, Breathing (Settings)" in _status(window)


def test_prefs_round_trip_and_defaults(tmp_path):
    p = tmp_path / "aa.json"
    defaults = {"intervals": True, "breathing": True, "save_session": False}
    assert analyze_all_prefs.load(p) == defaults
    analyze_all_prefs.save({"intervals": False, "breathing": True}, p)
    assert analyze_all_prefs.load(p) == {**defaults, "intervals": False}
    p.write_text("{not json", encoding="utf-8")
    assert analyze_all_prefs.load(p) == defaults


def test_session_saved_when_analyze_all_ends_if_asked(qtbot, window, monkeypatch):
    """Settings' "Save the session when Analyze all ends": saved once the
    chain runs through, not when it stopped early, not when unticked."""
    from types import SimpleNamespace
    saved = []
    monkeypatch.setattr(window.session, "save", lambda: saved.append(1))
    window._analyze_all_finished(SimpleNamespace(stopped=None))
    assert saved == []                                   # off by default
    analyze_all_prefs.save({"intervals": True, "breathing": True,
                            analyze_all_prefs.SAVE_SESSION: True})
    window._analyze_all_finished(SimpleNamespace(stopped="stopped"))
    assert saved == []
    window._analyze_all_finished(SimpleNamespace(stopped=None))
    assert saved == [1]


def test_settings_offer_the_save_after_analyze_all(qtbot, window):
    from ecg.qt.dialogs.settings_dialog import SettingsDialog
    dlg = window.settings if isinstance(getattr(window, "settings", None), SettingsDialog) \
        else SettingsDialog(window)
    assert not dlg.chk_aa_save.isChecked()
    dlg.chk_aa_save.setChecked(True)
    assert analyze_all_prefs.load()[analyze_all_prefs.SAVE_SESSION] is True
    assert analyze_all_prefs.load()["intervals"] is True
    dlg.chk_aa_save.setChecked(False)
