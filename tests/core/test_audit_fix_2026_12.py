"""Bugs of the 13/11 audit still open at the 10/12 audit, each reproduced
before its fix: user segment templates wiped by a save over an unreadable
file, the band-pass low cut-off floor, unsigned-integer channels refused,
a channel's start time read as its sample interval; and the preferences
written in one step."""
from __future__ import annotations

import json
from types import SimpleNamespace

import numpy as np
import pytest
from scipy.signal import welch

from ecg.core import segment_plan as sp
from ecg.core.filtering import bandpass, bandpass_band, filter_description
from ecg.io.loaders import _detect_fs_from_mat, _pick_best_channel
from ecg.io.safe_write import write_text_atomic


def _template(name: str) -> "sp.SegmentTemplate":
    return sp.SegmentTemplate(name, (sp.BUILTIN_TEMPLATES[0].windows[0],))


# ── segment templates ────────────────────────────────────────────────────

def test_save_over_an_unreadable_file_keeps_it_as_a_backup(tmp_path):
    path = tmp_path / "templates.json"
    sp.save_template(_template("Mine"), path)
    sp.save_template(_template("Other"), path)
    path.write_text(path.read_text(encoding="utf-8")[:-5], encoding="utf-8")  # cut short

    sp.save_template(_template("New"), path)

    assert [t.name for t in sp.user_templates(path)] == ["New"]
    backup = tmp_path / "templates.json.bak"
    assert backup.exists()
    # The two templates the unreadable file held are still in the backup.
    text = backup.read_text(encoding="utf-8")
    assert '"Mine"' in text and '"Other"' in text


def test_delete_over_an_unreadable_file_keeps_it_as_a_backup(tmp_path):
    path = tmp_path / "templates.json"
    path.write_text("{not json", encoding="utf-8")
    sp.delete_template("Anything", path)
    assert (tmp_path / "templates.json.bak").read_text(encoding="utf-8") == "{not json"
    assert json.loads(path.read_text(encoding="utf-8")) == {"templates": []}


def test_save_over_a_file_with_a_skipped_entry_keeps_it_as_a_backup(tmp_path):
    # Valid JSON, but one entry load_templates skips (no windows): the
    # rewrite would drop it, so the file is kept as .bak first.
    path = tmp_path / "templates.json"
    sp.save_template(_template("Mine"), path)
    data = json.loads(path.read_text(encoding="utf-8"))
    data["templates"].append({"name": "Hand-edited", "windows": []})
    path.write_text(json.dumps(data), encoding="utf-8")

    sp.save_template(_template("New"), path)

    assert [t.name for t in sp.user_templates(path)] == ["Mine", "New"]
    assert '"Hand-edited"' in (tmp_path / "templates.json.bak").read_text(encoding="utf-8")


def test_save_over_a_file_with_a_duplicate_name_keeps_it_as_a_backup(tmp_path):
    # Two valid entries of the same name: the loader keeps the first only,
    # so the rewrite would drop the second: the file is kept as .bak first.
    path = tmp_path / "templates.json"
    sp.save_template(_template("Mine"), path)
    data = json.loads(path.read_text(encoding="utf-8"))
    data["templates"].append(dict(data["templates"][0]))
    path.write_text(json.dumps(data), encoding="utf-8")

    sp.save_template(_template("New"), path)

    assert [t.name for t in sp.user_templates(path)] == ["Mine", "New"]
    bak = json.loads((tmp_path / "templates.json.bak").read_text(encoding="utf-8"))
    assert [d["name"] for d in bak["templates"]] == ["Mine", "Mine"]


def test_save_over_a_readable_file_makes_no_backup(tmp_path):
    path = tmp_path / "templates.json"
    sp.save_template(_template("Mine"), path)
    sp.save_template(_template("Other"), path)
    assert [t.name for t in sp.user_templates(path)] == ["Mine", "Other"]
    assert not (tmp_path / "templates.json.bak").exists()


# ── band-pass low cut-off ────────────────────────────────────────────────

@pytest.mark.parametrize("fs", [1000.0, 2000.0, 10000.0])
def test_the_default_1_hz_cut_off_is_applied_as_entered(fs):
    assert bandpass_band(1.0, 150.0, fs) == pytest.approx((1.0, 150.0))
    text = filter_description({"no_filter": False, "lp": 1.0, "hp": 150.0}, fs)
    assert text.startswith("Butterworth band-pass 1–150 Hz") and "clipped" not in text


def test_a_5_hz_component_passes_the_1_hz_high_pass_at_2_khz():
    # Under the former 0.01 × Nyquist floor (10 Hz at 2 kHz) a 5 Hz wave
    # lost most of its power; at 1 Hz it passes nearly whole.
    fs = 2000.0
    t = np.arange(int(60 * fs)) / fs
    x = np.sin(2 * np.pi * 5.0 * t)
    y = bandpass(x, fs, 1.0, 150.0)
    f, px = welch(x, fs=fs, nperseg=8192)
    _, py = welch(y, fs=fs, nperseg=8192)
    k = int(np.argmin(np.abs(f - 5.0)))
    assert py[k] / px[k] > 0.9
    assert np.all(np.isfinite(y))


def test_the_high_cut_off_is_still_clipped_below_nyquist():
    lo, hi = bandpass_band(1.0, 600.0, 1000.0)
    assert lo == pytest.approx(1.0) and hi == pytest.approx(495.0)


# ── channels ─────────────────────────────────────────────────────────────

def test_an_unsigned_integer_channel_is_auto_selected():
    sig = (np.sin(np.arange(5000) / 7.0) * 1000 + 2000).astype(np.uint16)
    arr, name, _keys = _pick_best_channel({"ecg_u16": sig, "time": np.arange(5000.0)}, "x")
    assert name == "ecg_u16"
    assert arr.dtype == np.float64 and arr[0] == pytest.approx(2000.0)


def test_a_channel_start_time_is_not_read_as_its_sample_interval():
    ch = SimpleNamespace(start=0.5, values=np.zeros(10))
    assert _detect_fs_from_mat({"ECG": ch}, "ECG") is None
    ch = SimpleNamespace(start=0.5, interval=0.0005, values=np.zeros(10))
    assert _detect_fs_from_mat({"ECG": ch}, "ECG") == 2000


# ── preferences written in one step ──────────────────────────────────────

def test_write_text_atomic_replaces_the_file_and_leaves_no_temporary(tmp_path):
    path = tmp_path / "prefs.json"
    path.write_text("old", encoding="utf-8")
    write_text_atomic(path, '{"a": 1}')
    assert path.read_text(encoding="utf-8") == '{"a": 1}'
    assert sorted(p.name for p in tmp_path.iterdir()) == ["prefs.json"]
