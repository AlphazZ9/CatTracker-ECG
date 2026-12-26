"""Work not saved in the session: asked about before it is lost (from Tom
ECG Analysis 6.5.0, ecg/ui/unsaved.py).

Opening another recording (Open, the recent files, another channel) or
closing the window resets every result and edit of the recording open. When
something there is not in its saved session -- peaks added or removed by
hand, noisy regions, annotations, breaths corrected, the Compare segments
rows, the Recording sheet, the LF band, results computed -- the app first
asks "Save the session?": Save (then go on once it is written), Don't save,
or Cancel.

What counts is a fingerprint of the user's work, taken when the session is
saved or restored (``mark_saved``) and compared when leaving. It holds only
what a person decides (``work_state``): the results themselves are counted
as "there are results", not by value, so a recomputation after a restore,
a breath auto-tune or a view change does not make a restored session look
unsaved. With no saved session yet the question comes only once there is
work (results, a hand edit, an annotation...), not after Open or Detect
Peaks alone.

The question itself is the interface's (ecg.qt.main_window.confirm_discard).
Analyze all can also save the session when it ends (Settings, "Analyze all
includes": *Save the session when Analyze all ends*; off by default;
ecg.io.analyze_all_prefs).
"""
from __future__ import annotations

import hashlib
import json
import logging
from typing import Any, Optional

from ecg.core.gaps import GAP_NOTE

log = logging.getLogger("ecg")


def _call(fn: Any, default: Any = None) -> Any:
    if not callable(fn):
        return default
    try:
        out = fn()
    except Exception as exc:          # a widget destroyed by a rebuild, a tab not built
        log.debug("unsaved work: %s not read (%s)", getattr(fn, "__name__", fn), exc)
        return default
    return default if out is None else out


def work_state(app: Any) -> "Optional[dict]":
    """The user's work on the recording open, as plain values (None: no
    recording open, or its signal not prepared: nothing a session holds)."""
    sig = getattr(app, "signal", None)
    if sig is None or getattr(sig, "filepath", None) is None or getattr(sig, "filtered", None) is None:
        return None
    det = app.detection
    an = app.analysis
    d = getattr(app, "__dict__", {})
    sc = d.get("session_ctrl")
    ac = d.get("analysis_ctrl")
    noise = [dict(r) for r in (an.noise_regions or [])
             if isinstance(r, dict) and str(r.get("note") or "") != GAP_NOTE]
    thr = _threshold(app)
    return {
        "file": sig.filepath,
        "manual_excluded": sorted(int(x) for x in (det.manual_excluded or [])),
        "manual_added": sorted(int(x) for x in (det.manual_added or [])),
        "threshold_frac": thr,
        "signal_inverted": bool(getattr(sig, "inverted", False)),
        "filter_params": _call(getattr(sc, "current_filter_params_dict", None), {}),
        "artifact_report": _call(getattr(ac, "current_artifact_report", None)),
        "annotations": [dict(a) for a in (an.annotations or []) if isinstance(a, dict)],
        "noise_regions": noise,
        "breathing_review": [dict(d) for d in (getattr(an, "breathing_review", None) or [])],
        "breathing_edits": [dict(d) for d in (getattr(an, "breathing_edits", None) or [])],
        "recording_fields": _call(getattr(sc, "recording_fields", None), {}),
        "compare_segments": _compare_work(_call(d.get("_compare_setup_snapshot"))),
        "analysis_window": [getattr(an, "t_start", None), getattr(an, "t_end", None)],
        "freq_band_preset": getattr(an, "freq_band_preset", None),
        "has_results": an.results is not None,
    }


def _threshold(app: Any) -> float:
    """The detection threshold set (the slider), 0.5 when none is shown."""
    sl = app.__dict__.get("sl_thr") if hasattr(app, "__dict__") else None
    try:
        return round(float(sl.get()), 6) if sl is not None else 0.5
    except (TypeError, ValueError, AttributeError, RuntimeError):
        return 0.5


# The Compare segments setup a person decides: the windows, the stimulus
# time, the reference, the colours, the block size (not the view shown).
# Whether the comparison was run is left out: a restored session re-runs it
# after the restore, and that is not a change.
_COMPARE_KEYS = ("rows", "stim", "ref", "colors", "block_s")


def _compare_work(setup: "Optional[dict]") -> "Optional[dict]":
    """The Compare segments setup as typed (None without a recording)."""
    if not isinstance(setup, dict):
        return None
    return {k: setup.get(k) for k in _COMPARE_KEYS}


def has_work(state: "Optional[dict]") -> bool:
    """Something in *state* that a session would keep and a click does not
    give back: results, a hand edit, an annotation, a noisy region..."""
    if not state:
        return False
    return bool(state["has_results"] or state["manual_excluded"] or state["manual_added"]
                or state["annotations"] or state["noise_regions"] or state["artifact_report"]
                or state["breathing_review"] or state["breathing_edits"]
                or str((state["compare_segments"] or {}).get("stim") or "").strip())


def fingerprint(state: "Optional[dict]") -> "Optional[str]":
    if state is None:
        return None
    text = json.dumps(state, sort_keys=True, default=str)
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


def mark_saved(app: Any) -> None:
    """The work as it stands is the one in the session (saved or restored)."""
    app._saved_work = fingerprint(work_state(app))


def forget(app: Any) -> None:
    """A new recording: nothing saved for it yet."""
    app._saved_work = None


def has_unsaved_work(app: Any) -> bool:
    state = work_state(app)
    if state is None:
        return False
    saved = getattr(app, "__dict__", {}).get("_saved_work")   # not FigureHost's no-op
    if saved is None:
        return has_work(state)
    return fingerprint(state) != saved


def leave_text(name: str, action: str) -> str:
    """The question asked before *action* (open another file, quit)."""
    return (f"{name or 'This recording'} has changes that are not in its saved session "
            f"(peak edits, annotations, noisy regions, segments or results).\n\n"
            f"Save the session before {action}?")
