# -*- coding: utf-8 -*-
"""
ecg.app.breathing_view
----------------------
The Breathing tab's figures and the helpers they read, toolkit-free: the trace with the
bursts and the activity envelope, the breathing rate over the recording
(with the heart rate), the distributions with the two rules that flag a
flagged breath, the rates around events, and the edit previews drawn under the mouse.
The Qt tab is ecg.qt.tabs.breathing_tab.
"""
from __future__ import annotations

import logging
from typing import Any, Optional, Sequence

import numpy as np

from ecg.app import theme as th
from ecg.experimental import breath_hr as bh
from ecg.experimental import respiration as resp

log = logging.getLogger("ecg")

VIEW_S = 10.0           # seconds of trace shown at a time (by default)
VIEW_SPANS = (("2 s", 2.0), ("5 s", 5.0), ("10 s", 10.0), ("30 s", 30.0), ("1 min", 60.0))
VIEW_MIN_S, VIEW_MAX_S = 1.0, 120.0     # the wheel zooms the trace within these
RATE_SMOOTH = 9         # breaths in the running median of the rate line
TEXT_DARK = "#3C4043"     # breaths removed by the user (× on the activity)
NOISE_COL = "#5F6368"    # rejected candidates (the noisy regions' grey of Detection)

# The views of the plot card: one or two graphs at a time.
V_TRACE, V_RATE, V_DIST, V_EVT = "Trace", "Rate over time", "Distributions", "Around events"
V_PHASE = "HR per breath"
V_SWING = "Swing vs rate"
VIEWS = (V_TRACE, V_RATE, V_DIST, V_PHASE, V_SWING, V_EVT)
SWING_MIN_CYCLES = 10   # Swing vs rate: fewer points than this is not drawn
EVT_PRE_S, EVT_POST_S = 30.0, 60.0      # Around events: the windows' defaults (s)
# Rate over time: the span shown (None: the whole recording)
RATE_SPANS = (("All", None), ("30 min", 1800.0), ("10 min", 600.0), ("2 min", 120.0))
RATE_MIN_SPAN = 20.0    # the closest the mouse wheel zooms (s)

# (key of breath_metrics, tile label, unit, format)
_TILES = (
    ("br_n", "Breaths", "", "{:.0f}"),
    ("br_rate", "Rate (median)", "/min", "{:.0f}"),
    ("br_iv_cv", "Interval CV", "%", "{:.1f}"),
    ("br_iv_rmssd", "Interval RMSSD", "ms", "{:.0f}"),
    ("br_burst_ms", "Burst duration", "ms", "{:.0f}"),
    ("rsa_bpm", "HR swing / breath", "bpm", "{:.1f}"),
    ("rsa_plv", "Breath–HR coupling", "", "{:.2f}"),
    ("br_hf_ms2", "HF at breathing rate", "ms²", "{:.2f}"),
    ("review", "Flagged breaths", "", "{:.0f}"),
)

_COUPLING_TILES = ("rsa_bpm", "rsa_plv", "br_hf_ms2")      # filled by the coupling
LONG_RULE = f"interval ≥ {resp.LONG_FACTOR:g}× the median of the ~9 around it"
LARGE_RULE = f"burst ≥ {resp.LARGE_FACTOR:g}× the median amplitude"
KIND_NAME = {"interval": "long interval", "burst": "large burst"}
FLAG_COL = "#B26A00"      # a flagged breath (amber, dark)
ANNOTATE = ("Off", "Breath", "Noise")    # what a click / a drag on the trace does
NOISE_MIN_S = 0.05        # a shorter drag in Noise mode is a click
BR_REFIND_MS = 600        # the breaths found again this long after the noise changed

HELP = (
    "Breaths are found as the bursts of fast activity between the beats (the "
    "respiratory muscles' EMG): the band-passed signal, the average beat taken "
    "off (Subtract beat; unticked: the beats blanked out), gives an activity "
    "envelope; each of its peaks is a breath. The noise stretches you mark are "
    "left out: the breaths are found again without them.\n\n"
    "Auto-tune picks, for this recording, the blanking around the beats, the band "
    "with the clearest breathing rhythm and the sensitivity k giving one regular "
    "burst per cycle. Find breaths uses the settings as typed (lower k finds weaker "
    "bursts).\n\n"
    "Flagged breaths: the breathing is irregular at places, and two rules point them out: a "
    "long interval (at least "
    f"{resp.LONG_FACTOR:g}× the median of the ~9 intervals around it: a missed burst, a "
    "gap) and a large burst (at least "
    f"{resp.LARGE_FACTOR:g}× the median amplitude: a deep breath, or noise from a "
    "movement or the cable). The Flagged breaths bar only shows where they are (◀ ▶); what "
    "you see there you settle by annotating.\n\n"
    "Annotate (Trace view): Breath — a click where a breath was missed adds one, on "
    "the top of the activity nearby that is not a breath yet; a click on a breath "
    "(its dot) removes it. Between two breaths close together, zoom in, or "
    "Shift+click: the breath is added exactly where you click. "
    "Noise — drag over a stretch too noisy to trust: its breaths leave every "
    "statistic, the intervals touching it leave the interval statistics; a click "
    "on a noise stretch removes it. The annotations are kept by time: they apply "
    "again when the breaths are found with other settings, and every count, "
    "Compare segments, the Group table and the CSV use them. Once you added or "
    "removed breaths, the bar says how much correcting the detection needed: the "
    "share of your breaths it found, and of its own the share you kept.\n\n"
    "HR per breath: every breath cycle is stretched to the same "
    "length and the heart rate averaged over them, so you see whether the heart "
    "speeds up and slows down with each breath (the respiratory sinus arrhythmia). "
    "Breath\u2013HR coupling is how alike that swing is from one cycle to the next: "
    "0 on average when the two are unrelated (so no shuffled control is needed), 1 "
    "when the heart rate peaks at the same point of every cycle. It says the two go "
    "together, not that one drives the other: the breathing is read on the ECG "
    "trace, so a movement stirs both at once.\n\n"
    "Swing vs rate: one point per breath cycle, its swing against its own "
    "breathing rate, with the straight line through the points. The swing follows "
    "the breathing rate on its own \u2014 slower breathing leaves the vagus longer to "
    "act, so the swing grows without the vagal drive changing \u2014 so two conditions "
    "that breathe at different rates cannot be compared on the swing alone. A clear "
    "slope here means the rate has to be taken into account; a flat cloud means it "
    "can be set aside. HF power at the breathing rate is not given for a stretch "
    "where the breathing is past half the heart rate: one interval per beat cannot "
    "carry it, and the tile says how much was left out for that reason.\n\n"
    "Keys: A add the possible breath (circled in orange in a long interval), "
    "← → the previous / next flagged breath.\n\n"
    "Save session keeps the settings and your annotations; the breaths are found "
    "again with them when the tab opens."
)


def recording_inputs(app: "Any") -> "tuple[np.ndarray, float, np.ndarray, float]":
    """(raw trace, fs, accepted R peaks, time of its first sample) of the
    recording open; ValueError when there is none or no beats yet."""
    x = app.signal.raw
    rp = app.detection.rpeaks_ok
    if x is None or not len(x):
        raise ValueError("Open a recording first.")
    if rp is None or not len(rp):
        raise ValueError("Detect the beats first (Detect peaks): the breaths are looked "
                         "for between them.")
    t = app.signal.time
    t0 = float(t[0]) if t is not None and len(t) else 0.0
    return np.asarray(x, dtype=np.float64), float(app.signal.fs), np.asarray(rp), t0


def _events(app: "Any") -> "dict[str, Any]":
    """The annotations of the recording, in the trace's time (the stand-in
    apps of the tests may have none). Only them: the Spike2 marker channels
    and the noisy regions crowded the breaths out."""
    an = getattr(app, "analysis", None)
    return {"ann": list(getattr(an, "annotations", None) or ())}


def _draw_events(ax: Any, ev: "Optional[dict]", lo: float, hi: float, labels: bool = True) -> int:
    """The annotations (shaded, labelled) between *lo* and *hi*; returns how many."""
    if not ev:
        return 0
    P = th.PLOT
    n = 0
    for a in ev.get("ann", ()):
        ts, te = float(a.get("t_start", 0.0)), float(a.get("t_end", a.get("t_start", 0.0)))
        if te < lo or ts > hi:
            continue
        col = a.get("color") or th.ORANGE_DARK
        ax.axvspan(ts, max(te, ts), color=col, alpha=0.10, lw=0, zorder=0)
        ax.axvline(ts, color=col, lw=1.2, alpha=0.85, zorder=6)
        if te > ts:
            ax.axvline(te, color=col, lw=0.7, ls="--", alpha=0.5, zorder=6)
        if labels and a.get("label"):
            ax.text(max(ts, lo), 1.0, " " + str(a["label"]), transform=ax.get_xaxis_transform(),
                    ha="left", va="top", fontsize=7, color=col, fontweight="bold", zorder=8,
                    clip_on=True, bbox=dict(boxstyle="round,pad=0.15", fc=P["axes"], ec=col,
                                            alpha=0.85, lw=0.6))
        n += 1
    return n


def _style(ax: Any) -> None:
    P = th.PLOT
    ax.set_facecolor(P["axes"])
    ax.grid(True, axis="x", color=P["grid"], lw=0.5)
    ax.tick_params(colors=P["muted"], labelsize=8)
    ax.yaxis.label.set_color(P["text"])
    ax.xaxis.label.set_color(P["text"])
    ax.title.set_color(P["text"])
    for s in ax.spines.values():
        s.set_color(P["border"])


def _cand_look(c: dict, noisy: bool) -> "tuple[str, str]":
    """(colour, text) of a flagged breath: still one, or in a noise stretch."""
    if noisy:
        return NOISE_COL, "in noise"
    return FLAG_COL, KIND_NAME[c["kind"]] + " ?"


def _legend(ax: Any, handles: "Optional[list]" = None) -> None:
    P = th.PLOT
    h, l_ = ax.get_legend_handles_labels()
    if handles:
        h = h + handles
        l_ = l_ + [x.get_label() for x in handles]
    if h:
        ax.legend(h, l_, loc="lower right", bbox_to_anchor=(1.0, 1.0), fontsize=7,
                  frameon=False, labelcolor=P["text"], ncol=len(h), borderaxespad=0.2)


def _cand_handles() -> list:
    from matplotlib.patches import Patch
    return [Patch(fc="none", ec=FLAG_COL, hatch="///", label="flagged breath"),
            Patch(fc=NOISE_COL, alpha=0.25, ec=NOISE_COL, hatch="xx", label="noise")]


TRACE_MAX_PTS = 12000    # a wide trace is drawn as the min and max of each bin


def _minmax(t: np.ndarray, y: np.ndarray, n: int = TRACE_MAX_PTS
            ) -> "tuple[np.ndarray, np.ndarray]":
    """*t*, *y*, or for more than *n* points the min and max of n / 2 bins
    (each spike kept, a minute of trace drawn as fast as ten seconds)."""
    if len(y) <= n:
        return t, y
    k = len(y) // (n // 2)
    m = (len(y) // k) * k
    yb = y[:m].reshape(-1, k)
    tb = t[:m].reshape(-1, k)
    lo, hi = yb.argmin(axis=1), yb.argmax(axis=1)
    first = np.minimum(lo, hi)
    second = np.maximum(lo, hi)
    rows = np.arange(len(yb))
    tt = np.column_stack([tb[rows, first], tb[rows, second]]).ravel()
    yy = np.column_stack([yb[rows, first], yb[rows, second]]).ravel()
    return tt, yy


def draw_trace(fig: Any, res: "resp.Breaths", x: np.ndarray, fs: float, t0: float,
               view: float, cands: "Sequence[dict]" = (), review: "Sequence[dict]" = (),
               current: "Optional[dict]" = None, ev: "Optional[dict]" = None,
               edits: "Sequence[dict]" = (), width: float = VIEW_S) -> None:
    """The ECG with the bursts (shaded) and the activity envelope with one dot
    per breath, *view* .. *view* + *width* s from the trace start; the flagged
    flagged breaths, the noise stretches and the annotations."""
    P = th.PLOT
    gs = fig.add_gridspec(2, 1, height_ratios=(1.15, 1.0))
    ax1 = fig.add_subplot(gs[0])
    ax2 = fig.add_subplot(gs[1], sharex=ax1)
    dur = len(x) / fs
    a = max(0.0, min(view, dur - width))
    b = min(dur, a + width)
    i0, i1 = int(a * fs), int(b * fs)
    ax1.plot(*_minmax(t0 + np.arange(i0, i1) / fs, x[i0:i1]), lw=0.5, color=P["raw"])
    shown = (res.t_off >= a) & (res.t_on <= b)
    for on, off in zip(res.t_on[shown], res.t_off[shown]):
        ax1.axvspan(t0 + on, t0 + off, color=th.ORANGE, alpha=0.22, lw=0, zorder=0)
    spans = resp.noise_spans(review)
    for na, nb in spans:
        if nb < a or na > b:
            continue
        for ax in (ax1, ax2):
            ax.axvspan(t0 + na, t0 + nb, fc=NOISE_COL, alpha=0.18, ec=NOISE_COL,
                       hatch="xx", lw=0.8, zorder=1)
    for c in cands:
        if c["t_end"] < a or c["t"] > b:
            continue
        noisy = resp.in_noise(c, spans)
        col, text = _cand_look(c, noisy)
        cur = current is not None and current["kind"] == c["kind"] and current["t"] == c["t"]
        lw = 2.2 if cur else 0.9
        if not noisy:
            for ax in (ax1, ax2):
                ax.axvspan(t0 + c["t"], t0 + c["t_end"], zorder=1, fc="none", ec=col,
                           hatch="///", lw=lw)
        ax1.text(t0 + (c["t"] + c["t_end"]) / 2, 0.97, text, transform=ax1.get_xaxis_transform(),
                 ha="center", va="top", fontsize=8, fontweight="bold", color=col, zorder=9,
                 bbox=dict(boxstyle="round,pad=0.15", fc=P["axes"], ec=col if cur else "none",
                           alpha=0.9, lw=1.0))
    ax1.set_ylabel("ECG")
    m = (res.env_t >= a) & (res.env_t <= b)
    base = float(np.median(res.envelope))
    ax2.plot(t0 + res.env_t[m], res.envelope[m], lw=0.6, color=P["muted"],
             label="EMG activity")
    ax2.plot(t0 + res.env_t[m], res.smooth[m] + base, lw=1.2, color=P["signal"],
             label="smoothed")
    pm = (res.t_peak >= a) & (res.t_peak <= b)
    man = res.manual if len(res.manual) == res.n else np.zeros(res.n, bool)
    found = pm & ~man
    ax2.plot(t0 + res.t_peak[found], np.interp(res.t_peak[found], res.env_t, res.smooth) + base,
             "o", ms=4, color=th.ORANGE_DARK, label="breath (top of its burst)")
    added = pm & man
    if added.any() or any(e.get("op") == "add" for e in edits):
        ax2.plot(t0 + res.t_peak[added],
                 np.interp(res.t_peak[added], res.env_t, res.smooth) + base, "o", ms=7,
                 mfc="none", mew=1.8, color=th.GREEN, label="added by you", zorder=10)
        for p in res.t_peak[added]:
            ax1.axvline(t0 + p, color=th.GREEN, lw=1.0, alpha=0.8, zorder=4)
    # removed and not put back (a breath added there since shows as added)
    gone = [float(e["t"]) for e in edits
            if e.get("op") == "remove" and a <= float(e.get("t", -1)) <= b
            and not (res.n and np.min(np.abs(res.t_peak - float(e["t"]))) <= resp.EDIT_MATCH_S)]
    if gone or any(e.get("op") == "remove" for e in edits):
        g = np.asarray(gone, dtype=float)
        ax2.plot(t0 + g, np.interp(g, res.env_t, res.smooth) + base if len(g) else g, "x",
                 ms=8, mew=2.0, color=TEXT_DARK, label="removed by you", zorder=10)
        for p in g:
            ax1.axvline(t0 + p, color=TEXT_DARK, lw=1.0, ls=":", alpha=0.8, zorder=4)
    maybe = [float(c["maybe"]) for c in cands
             if c.get("maybe") is not None and a <= c["maybe"] <= b
             and not resp.in_noise(c, spans)]
    if maybe:
        g = np.asarray(maybe)
        ax2.plot(t0 + g, np.interp(g, res.env_t, res.smooth) + base, "o", ms=9, mfc="none",
                 mew=1.6, ls="none", color=FLAG_COL, label="possible breath ?", zorder=10)
        for p in g:
            ax1.axvline(t0 + p, color=FLAG_COL, lw=1.0, ls="--", alpha=0.9, zorder=4)
    ax2.set_ylabel("Activity")
    ax2.set_xlabel("Time (s)")
    for ax in (ax1, ax2):
        _draw_events(ax, ev, t0 + a, t0 + b, labels=ax is ax1)
        _style(ax)
    from matplotlib.patches import Patch
    _legend(ax1, [Patch(fc=th.ORANGE, alpha=0.3, label="breath (burst)")] + _cand_handles())
    _legend(ax2)
    ax1.tick_params(labelbottom=False)
    ax1.set_xlim(t0 + a, t0 + b)


def rate_trend(res: "resp.Breaths", n: int = RATE_SMOOTH,
               review: "Sequence[dict]" = ()) -> "tuple[np.ndarray, np.ndarray]":
    """(time, breaths / min): the running median of *n* breaths of the rate,
    the line of the rate over time (one breath's rate jumps too much to
    read)."""
    t_r, rate = resp.rate_series(res, review)
    if len(rate) < 3:
        return t_r, rate
    from scipy.ndimage import median_filter
    return t_r, median_filter(rate, size=min(n, len(rate)), mode="nearest")


def draw_rate(fig: Any, res: "resp.Breaths", t0: float, view: float = 0.0,
              rpeaks: "Optional[np.ndarray]" = None, fs: float = 1.0,
              cands: "Sequence[dict]" = (), review: "Sequence[dict]" = (),
              ev: "Optional[dict]" = None,
              span: "Optional[tuple[float, float]]" = None,
              show_median: bool = True, width: float = VIEW_S) -> None:
    """The breathing rate over the recording (a line: the median of
    RATE_SMOOTH breaths, over the rate of each breath, faint) with the heart
    rate, the flagged events and the annotations. One graph; the intervals
    in noise are left out. *span*: the seconds shown (from the start; None,
    all of it), the rate axis fitted to them; *show_median*: the dashed line
    of the median rate of the whole recording."""
    P = th.PLOT
    ax = fig.add_subplot(111)
    t_r, rate = resp.rate_series(res, review)
    tt, trend = rate_trend(res, review=review)
    lo_t, hi_t = t0, t0 + float(res.env_t[-1]) if len(res.env_t) else t0 + 1.0
    if span is not None:
        lo_t, hi_t = t0 + span[0], t0 + span[1]
    if len(rate):
        ax.plot(t0 + t_r, rate, lw=0.5, color=P["signal"], alpha=0.25,
                label="each breath (60 / its interval)")
        ax.plot(t0 + tt, trend, lw=1.8, color=P["signal"],
                label=f"breathing rate (median of {RATE_SMOOTH} breaths)")
        if show_median:
            # Of the rates drawn: the excluded intervals left out, as above.
            med_rate = float(np.median(rate))
            ax.axhline(med_rate, ls="--", lw=0.8, color=P["muted"], alpha=0.8)
            ax.text(1.0, med_rate, " median", transform=ax.get_yaxis_transform(),
                    ha="left", va="center", fontsize=7, color=P["muted"], clip_on=False)
        seen = (t0 + t_r >= lo_t) & (t0 + t_r <= hi_t)
        q1, q99 = np.percentile(rate[seen] if seen.sum() >= 3 else rate, [1, 99])
        pad = 0.15 * max(1e-6, q99 - q1)
        ax.set_ylim(max(0.0, q1 - pad), q99 + 2.2 * pad)
    ax.axvspan(t0 + view, t0 + view + width, color=P["grid"], alpha=0.6, lw=0, zorder=0)
    spans = resp.noise_spans(review)
    for na, nb in spans:
        ax.axvspan(t0 + na, t0 + nb, fc=NOISE_COL, alpha=0.18, ec=NOISE_COL, hatch="xx",
                   lw=0.5, zorder=1)
    for c in cands:
        noisy = resp.in_noise(c, spans)
        col, _text = _cand_look(c, noisy)
        mk = "v" if c["kind"] == "burst" else "|"
        ax.plot([t0 + c["t"]], [0.97], mk, transform=ax.get_xaxis_transform(), ms=9,
                mew=2, color=col, mfc=col if noisy else "none", zorder=9, clip_on=False)
    from matplotlib.lines import Line2D
    extra = [Line2D([], [], ls="none", marker="v", color=FLAG_COL, ms=7, label="large burst"),
             Line2D([], [], ls="none", marker="|", mew=2, color=FLAG_COL, ms=9,
                    label="long interval"),
             Line2D([], [], ls="none", marker="|", mew=2, color=NOISE_COL, ms=9,
                    label="in noise")]
    ax.set_ylabel("Breaths / min")
    ax.set_xlabel("Time (s)  ·  click to see the trace there")
    if rpeaks is not None and len(rpeaks) > 2:
        rp = np.asarray(rpeaks, dtype=float)
        hr = 60.0 * fs / np.diff(rp)
        ok_ = (hr > 0) & np.isfinite(hr)
        tw = ax.twinx()
        th_ = t0 + rp[1:][ok_] / fs
        hr = hr[ok_]
        step = max(1, len(hr) // 3000)
        k = max(1, int(5.0 / max(1e-9, np.median(np.diff(rp)) / fs)))
        from scipy.ndimage import median_filter
        tw.plot(th_[::step], median_filter(hr, size=k, mode="nearest")[::step], lw=1.0,
                color=P["threshold"], alpha=0.8, label="heart rate (5 s median)")
        tw.set_ylabel("HR (bpm)", color=P["threshold"])
        tw.tick_params(colors=P["muted"], labelsize=8)
        for s in tw.spines.values():
            s.set_color(P["border"])
        extra += tw.get_legend_handles_labels()[0]
    _draw_events(ax, ev, lo_t, hi_t)
    _style(ax)
    _legend(ax, extra)
    ax.set_xlim(lo_t, hi_t)


def draw_distributions(fig: Any, res: "resp.Breaths", cands: "Sequence[dict]" = (),
                       review: "Sequence[dict]" = ()) -> None:
    """The breath intervals and the burst amplitudes (log scale), each with
    the threshold that flags an event: the two rules, drawn."""
    P = th.PLOT
    ax = fig.add_subplot(121)
    bx = fig.add_subplot(122)
    n_c = {k: [0, 0] for k in ("interval", "burst")}     # [flagged, in noise]
    spans = resp.noise_spans(review)
    for c in cands:
        n_c[c["kind"]][0] += 1
        if resp.in_noise(c, spans):
            n_c[c["kind"]][1] += 1
    iv = res.intervals * 1000.0
    if len(iv):
        med = float(np.median(iv))
        hi = max(float(np.percentile(iv, 99.5)) * 1.1, resp.LONG_FACTOR * med * 1.15)
        ax.hist(iv[iv <= hi], bins=60, color=P["signal"], alpha=0.8)
        ax.axvline(med, ls="--", lw=0.9, color=P["muted"])
        ax.axvline(resp.LONG_FACTOR * med, lw=1.6, color=FLAG_COL)
        ax.text(med, 1.0, "median ", transform=ax.get_xaxis_transform(), ha="right",
                va="top", fontsize=7, color=P["muted"])
        # The rule is local (each interval against the ~9 around it): this
        # line is its whole-recording reference, and says so.
        ax.text(resp.LONG_FACTOR * med, 0.97,
                f" {resp.LONG_FACTOR:g}× the overall median (reference)\n"
                f" each interval is flagged at ≥ {resp.LONG_FACTOR:g}×\n"
                " the median of the ~9 around it",
                transform=ax.get_xaxis_transform(), ha="left", va="top", fontsize=7,
                color=FLAG_COL)
        ax.set_xlim(0, hi)
    ax.set_title(f"Intervals between breaths  ·  long: {n_c['interval'][0]} flagged, "
                 f"{n_c['interval'][1]} in noise", loc="left", fontsize=9)
    ax.set_xlabel("Breath interval (ms)")
    ax.set_ylabel("Count")
    amp = res.amplitude if len(res.amplitude) == res.n else res.prominence
    amp = amp[np.isfinite(amp) & (amp > 0)]
    if len(amp) > 1:
        ma = float(np.median(amp))
        lo_, hi_ = float(amp.min()), max(float(amp.max()), resp.LARGE_FACTOR * ma) * 1.1
        bx.hist(amp, bins=np.geomspace(lo_, hi_, 60), color=P["muted"], alpha=0.8)
        bx.set_xscale("log")
        bx.axvline(ma, ls="--", lw=0.9, color=P["muted"])
        bx.axvline(resp.LARGE_FACTOR * ma, lw=1.6, color=FLAG_COL)
        bx.text(ma, 1.0, "median ", transform=bx.get_xaxis_transform(), ha="right",
                va="top", fontsize=7, color=P["muted"])
        bx.text(resp.LARGE_FACTOR * ma, 0.97,
                f" flagged: ≥ {resp.LARGE_FACTOR:g}× the median",
                transform=bx.get_xaxis_transform(), ha="left", va="top", fontsize=7,
                color=FLAG_COL)
        from matplotlib.ticker import FuncFormatter, LogLocator, NullFormatter
        bx.xaxis.set_major_locator(LogLocator(subs=(1.0, 2.0, 5.0)))
        bx.xaxis.set_major_formatter(FuncFormatter(lambda v, _p: f"{v:g}"))
        bx.xaxis.set_minor_formatter(NullFormatter())
    bx.set_title(f"Burst amplitudes  ·  large: {n_c['burst'][0]} flagged, "
                 f"{n_c['burst'][1]} in noise", loc="left", fontsize=9)
    bx.set_xlabel("Burst amplitude (EMG activity, log scale)")
    bx.set_ylabel("Count")
    for a_ in (ax, bx):
        _style(a_)


def events_in_trace(annotations: "Sequence[dict]", label: str, t0: float
                    ) -> "tuple[list[tuple[float, str]], list[float], np.ndarray]":
    """(the events of the label filter: (onset, label) in s from the trace
    start; the starts of the other annotations; each event's duration, s).
    The onset is the annotation's start ("All": every annotation)."""
    from ecg.app.event_locked_view import other_annotation_onsets, select_events
    ev = select_events(annotations, label)
    others = other_annotation_onsets(annotations, ev)
    dur = []
    for o, lab in ev:
        d = [float(a.get("t_end", o)) - float(a.get("t_start", o)) for a in annotations
             if abs(float(a.get("t_start", -1e18)) - o) < 1e-6
             and str(a.get("label") or "") == lab]
        dur.append(max(0.0, max(d)) if d else 0.0)
    return ([(o - t0, lab) for o, lab in ev], [o - t0 for o in others],
            np.asarray(dur, dtype=float))


def draw_around_events(fig: Any, er: "Optional[bh.EventResponse]", message: str = "") -> None:
    """The breathing rate (and the heart rate) around each event: one faint
    line per event, the median ± MAD over them, the onset at 0 and the
    median duration of the events shaded; the test of the change in each
    title. *er* None: *message* alone."""
    P = th.PLOT
    if er is None:
        ax = fig.add_subplot(111)
        ax.axis("off")
        ax.text(0.5, 0.5, message, ha="center", va="center", fontsize=10, color=P["muted"],
                wrap=True, transform=ax.transAxes)
        return
    keys = [k for k, _n, _u in bh.EVENT_SERIES if k in er.traces]
    axes = [fig.add_subplot(len(keys), 1, 1)]
    for i in range(1, len(keys)):
        axes.append(fig.add_subplot(len(keys), 1, i + 1, sharex=axes[0]))
    dur = float(np.median(er.durations)) if len(er.durations) else 0.0
    for ax, key in zip(axes, keys):
        name, unit = next((n, u) for k, n, u in bh.EVENT_SERIES if k == key)
        col = P["signal"] if key == "br" else P["threshold"]
        tr = np.atleast_2d(er.traces[key])
        valid = (er.table[f"{key}_valid"].to_numpy(bool) if f"{key}_valid" in er.table
                 else np.ones(len(tr), bool))
        for row, ok in zip(tr, valid):
            ax.plot(er.t_rel, row, lw=0.6, color=col if ok else P["muted"],
                    alpha=0.25 if ok else 0.15)
        med, mad = er.summary[key]
        ax.fill_between(er.t_rel, med - mad, med + mad, color=col, alpha=0.18, lw=0,
                        label="median ± MAD")
        n_ok = int(valid.sum())
        ax.plot(er.t_rel, med, lw=2.0, color=col,
                label=f"median of {n_ok} event{'s' if n_ok != 1 else ''}")
        ax.axvline(0.0, color=th.ORANGE_DARK, lw=1.2)
        if dur > 0:
            ax.axvspan(0.0, dur, color=th.ORANGE, alpha=0.10, lw=0, zorder=0)
        t = er.tests.get(key) or {}
        for lo, hi, v in ((-er.pre_s, 0.0, t.get("median_pre")),
                          (0.0, er.post_s, t.get("median_post"))):
            if v is not None and np.isfinite(v):
                ax.hlines(v, lo, hi, colors=P["muted"], linestyles="--", lw=0.9)
        ax.set_ylabel(f"{name} ({unit})")
        ax.set_title(er.text(key), fontsize=9, loc="left", color=P["text"])
        _style(ax)
        _legend(ax)
    axes[-1].set_xlabel("Time from the event onset (s)  ·  dashed: the median before / after"
                        + ("  ·  shaded: the event's median duration" if dur > 0 else ""))
    for ax in axes[:-1]:
        ax.tick_params(labelbottom=False)
    axes[0].set_xlim(-er.pre_s, er.post_s)


def draw_phase(fig: Any, cp: "Optional[bh.Coupling]", message: str = "") -> None:
    """The heart rate over the breath cycle: its mean (± standard error) in
    each twelfth of the cycle, 0 % at the breath's burst, with the coupling
    score. *cp* None or too few cycles: *message* alone."""
    P = th.PLOT
    bins = np.asarray(getattr(cp, "phase_bins", np.array([])), dtype=float)
    if cp is None or not len(bins) or not np.isfinite(bins).any():
        ax = fig.add_subplot(111)
        ax.axis("off")
        ax.text(0.5, 0.5, message or
                f"Fewer than {bh.PLV_MIN_CYCLES} breath cycles with "
                f"{bh.PLV_MIN_BEATS} beats: nothing to show.",
                ha="center", va="center", fontsize=10, color=P["muted"], wrap=True,
                transform=ax.transAxes)
        return
    ax = fig.add_subplot(111)
    n = len(bins)
    centre = 100.0 * (np.arange(n) + 0.5) / n
    sem = np.asarray(cp.phase_sem, dtype=float)
    ax.axhline(0.0, color=P["muted"], lw=0.8)
    ax.fill_between(centre, bins - sem, bins + sem, color=P["signal"], alpha=0.20, lw=0,
                    label="mean ± standard error")
    ax.plot(centre, bins, "o-", color=P["signal"], lw=1.6, ms=4)
    if np.isfinite(cp.plv_phase_pct):
        ax.axvline(cp.plv_phase_pct, color=th.ORANGE_DARK, lw=1.2,
                   label=f"HR peak, {cp.plv_phase_pct:.0f} % of the cycle")
    ax.set_xlim(0, 100)
    ax.set_xlabel("Position in the breath cycle (%)  ·  0 % = the breath's burst  ·  "
                  "coupling: 0 = unrelated, 1 = the same swing every breath")
    ax.set_ylabel("Heart rate − the cycle's mean (bpm)")
    ax.set_title(f"Coupling {cp.plv:.2f}  ·  swing {cp.plv_amp_bpm:.1f} bpm  ·  "
                 f"{cp.plv_cycles} breath cycles", fontsize=9, loc="left", color=P["text"])
    _style(ax)
    _legend(ax)


def _spearman(a: np.ndarray, b: np.ndarray) -> float:
    """Spearman's rho of *a* and *b*: Pearson's r of their ranks, ties
    averaged. A few wild swings (a cycle with a missed beat) then weigh no
    more than any other point."""
    def ranks(v: np.ndarray) -> np.ndarray:
        order = np.argsort(v, kind="mergesort")
        r = np.empty(len(v), dtype=float)
        r[order] = np.arange(len(v), dtype=float)
        # Ties share the mean of their ranks.
        sv = v[order]
        i = 0
        while i < len(sv):
            j = i
            while j + 1 < len(sv) and sv[j + 1] == sv[i]:
                j += 1
            if j > i:
                r[order[i:j + 1]] = np.mean(r[order[i:j + 1]])
            i = j + 1
        return r
    ra, rb = ranks(np.asarray(a, float)), ranks(np.asarray(b, float))
    if np.std(ra) == 0 or np.std(rb) == 0:
        return float("nan")
    return float(np.corrcoef(ra, rb)[0, 1])


def draw_swing_vs_rate(fig: Any, cp: "Optional[bh.Coupling]", message: str = "") -> None:
    """The heart rate's swing of each breath cycle against that cycle's own
    breathing rate, with the straight line through the points and the rank
    correlation.

    The swing follows the breathing rate by itself: slower breathing leaves
    the vagus longer to act, so the swing grows without the vagal drive
    changing at all. Two conditions breathing at different rates therefore
    cannot be compared on the swing alone, and this is the graph that shows
    whether that is what is happening. *cp* None or too few cycles:
    *message* alone.

    Spearman's rho, not Pearson's r: a cycle holding a missed or an extra
    beat gives a swing of hundreds of bpm, and a handful of those decide a
    Pearson r. The same few points would flatten the axis, so it is cut
    just above the bulk and the points left outside are counted in the
    title rather than dropped.
    """
    P = th.PLOT
    swing = np.asarray(getattr(cp, "per_cycle", np.array([])), dtype=float)
    rate = np.asarray(getattr(cp, "per_cycle_rate", np.array([])), dtype=float)
    ok = (np.isfinite(swing) & np.isfinite(rate) & (rate > 0)
          if len(swing) == len(rate) else np.zeros(0, dtype=bool))
    if cp is None or int(ok.sum()) < SWING_MIN_CYCLES:
        ax = fig.add_subplot(111)
        ax.axis("off")
        ax.text(0.5, 0.5, message or
                f"Fewer than {SWING_MIN_CYCLES} breath cycles measured: nothing to show.",
                ha="center", va="center", fontsize=10, color=P["muted"], wrap=True,
                transform=ax.transAxes)
        return
    swing, rate = swing[ok], rate[ok]
    ax = fig.add_subplot(111)
    ax.plot(rate, swing, "o", color=P["signal"], ms=3.5, alpha=0.45, mew=0)
    med = float(np.median(swing))
    rho = float("nan")
    if len(swing) > 2 and np.std(rate) > 0 and np.std(swing) > 0:
        rho = _spearman(rate, swing)
        slope, intercept = np.polyfit(rate, swing, 1)
        xs = np.array([rate.min(), rate.max()], dtype=float)
        ax.plot(xs, slope * xs + intercept, "-", color=th.ORANGE_DARK, lw=1.6,
                label=f"least squares, {slope:+.2f} bpm per breath/min")
    ax.axhline(med, color=P["muted"], lw=1.0, ls="--", label=f"median swing {med:.1f} bpm")
    # The axis on the bulk: a few cycles with a missed or an extra beat
    # swing by hundreds of bpm and would leave the rest a flat line.
    top = max(float(np.percentile(swing, 99)) * 1.15, med * 3.0, med + 1.0)
    n_out = int(np.sum(swing > top))
    if n_out:
        ax.set_ylim(min(0.0, float(swing.min())), top)
    ax.set_xlabel("That cycle's breathing rate (/min)   ·   "
                  + ("the swing follows the breathing rate here: compare conditions at the "
                     "same rate" if np.isfinite(rho) and abs(rho) >= 0.3 else
                     "little dependence on the breathing rate"))
    ax.set_ylabel("HR swing in the cycle (bpm)")
    title = f"{len(swing)} breath cycles"
    if np.isfinite(rho):
        title = f"rho = {rho:+.2f}  ·  " + title
    if n_out:
        title += f"  ·  {n_out} above the axis (a missed or an extra beat)"
    ax.set_title(title, fontsize=9, loc="left", color=P["text"], pad=14)
    _style(ax)
    _legend(ax)


def draw_breathing(fig: Any, res: "resp.Breaths", x: np.ndarray, fs: float, t0: float,
                   view: float, rpeaks: "Optional[np.ndarray]" = None,
                   which: str = V_TRACE, review: "Sequence[dict]" = (),
                   current: "Optional[dict]" = None, ev: "Optional[dict]" = None,
                   edits: "Sequence[dict]" = (),
                   rate_span: "Optional[tuple[float, float]]" = None,
                   show_median: bool = True,
                   events_resp: "Optional[bh.EventResponse]" = None,
                   events_msg: str = "", width: float = VIEW_S,
                   coupling: "Optional[bh.Coupling]" = None,
                   coupling_msg: str = "") -> None:
    """The view *which* of the breaths (V_TRACE, V_RATE, V_DIST, V_PHASE,
    V_SWING or V_EVT); *width*: the seconds of trace shown."""
    if which == V_PHASE:
        draw_phase(fig, coupling, coupling_msg)
        return
    if which == V_SWING:
        draw_swing_vs_rate(fig, coupling, coupling_msg)
        return
    if which == V_EVT:
        draw_around_events(fig, events_resp, events_msg)
        return
    cands = resp.candidates(res)
    if which == V_RATE:
        draw_rate(fig, res, t0, view, rpeaks, fs, cands, review, ev, rate_span, show_median,
                  width)
    elif which == V_DIST:
        draw_distributions(fig, res, cands, review)
    else:
        draw_trace(fig, res, x, fs, t0, view, cands, review, current, ev, edits, width)


HOVER_TEXT = {"add": "click: add a breath here", "remove": "click: remove this breath",
              "exists": "a breath is already here · Shift+click: add one exactly here"}
HOVER_TEXT_EXACT = "Shift+click: add a breath exactly here"
PICK_PX = 8     # a click removes a breath within this many pixels of its dot


def pick_s(event: Any) -> float:
    """How near a breath (s) a click at *event* removes it: PICK_PX on
    the axes clicked, at most resp.EDIT_MATCH_S (zoomed in, close breaths
    can be told apart)."""
    ax = getattr(event, "inaxes", None)
    try:
        lo, hi = ax.get_xlim()
        width = float(ax.bbox.width)
        if width > 0:
            return min(resp.EDIT_MATCH_S, PICK_PX * abs(hi - lo) / width)
    except Exception:
        pass
    return resp.EDIT_MATCH_S


def shift_held(event: Any) -> bool:
    """Shift held during the mouse *event* (an exact addition)."""
    mods = getattr(event, "modifiers", None) or ()
    return ("shift" in {str(m).lower() for m in mods}
            or "shift" in str(getattr(event, "key", "") or "").lower())


def breath_hover_marker(fig: Any, res: "resp.Breaths", pv: dict, t0: float) -> list:
    """The edit preview on the trace (resp.edit_preview *pv*): a breath to
    add, green, at the top of the activity it snaps to, with its burst on
    the ECG; a breath to remove, crossed; a breath already there, grey.
    Artists that leave the limits alone (drawn over the trace's render)."""
    from matplotlib.lines import Line2D
    from matplotlib.patches import Rectangle
    axes = [a for a in fig.axes if a.get_label() != "<colorbar>"]
    if len(axes) < 2 or not len(res.env_t):
        return []
    ax1, ax2 = axes[0], axes[1]
    p = float(pv["t"])
    lo, hi = sorted(ax2.get_xlim())
    if not (lo <= t0 + p <= hi):
        return []
    op = pv["op"]
    col = {"add": th.GREEN, "remove": TEXT_DARK, "exists": th.PLOT["muted"]}[op]
    y = float(np.interp(p, res.env_t, res.smooth)) + float(np.median(res.envelope))
    out: list = []
    if op in ("add", "remove") and pv.get("t_off", p) > pv.get("t_on", p):
        on, off = t0 + float(pv["t_on"]), t0 + float(pv["t_off"])
        for ax in (ax1, ax2):
            out.append(ax.add_artist(Rectangle(
                (on, 0), off - on, 1, transform=ax.get_xaxis_transform(),
                fc=col, alpha=0.16 if op == "add" else 0.10, ec=col, lw=1.0,
                ls="-" if op == "add" else ":", zorder=3)))
    out.append(ax1.add_artist(Line2D([t0 + p] * 2, [0, 1], transform=ax1.get_xaxis_transform(),
                                     color=col, lw=1.2, ls="--", zorder=8)))
    out.append(ax2.add_artist(Line2D(
        [t0 + p], [y], ls="none", zorder=11, color=col,
        **(dict(marker="x", ms=11, mew=2.4) if op == "remove" else
           dict(marker="o", ms=10, mfc="none", mew=2.0)))))
    text = HOVER_TEXT_EXACT if op == "add" and pv.get("exact") else HOVER_TEXT[op]
    out.append(ax2.annotate(text, xy=(t0 + p, y), xytext=(0, 12),
                            textcoords="offset points", ha="center", va="bottom",
                            fontsize=8, fontweight="bold", color=col, zorder=12,
                            annotation_clip=False,
                            bbox=dict(boxstyle="round,pad=0.2", fc=th.PLOT["axes"], ec=col,
                                      alpha=0.9, lw=0.8)))
    return out


def noise_hover_marker(fig: Any, pv: dict, t0: float) -> list:
    """Annotate Noise, under the mouse: the stretch being dragged (grey,
    hatched), the noise stretch a click would remove, or where a drag
    starts."""
    from matplotlib.lines import Line2D
    from matplotlib.patches import Rectangle
    axes = list(fig.axes)
    if len(axes) < 2:
        return []
    ax1, ax2 = axes[0], axes[1]
    out: list = []
    op = pv["op"]
    if op in ("noise", "unnoise"):
        a, b = t0 + float(pv["t_on"]), t0 + float(pv["t_off"])
        for ax in (ax1, ax2):
            out.append(ax.add_artist(Rectangle(
                (a, 0), max(b - a, 1e-6), 1, transform=ax.get_xaxis_transform(),
                fc=NOISE_COL, alpha=0.28 if op == "noise" else 0.10, ec=TEXT_DARK,
                lw=1.2, ls="-" if op == "noise" else "--", hatch="xx", zorder=3)))
        x_txt = (a + b) / 2
        text = (f"noise {b - a:.2f} s" if op == "noise"
                else "click: remove this noise stretch")
    else:
        x_txt = t0 + float(pv["t"])
        for ax in (ax1, ax2):
            out.append(ax.add_artist(Line2D([x_txt] * 2, [0, 1],
                                            transform=ax.get_xaxis_transform(),
                                            color=NOISE_COL, lw=1.0, ls="--", zorder=8)))
        text = "drag: mark noise"
    out.append(ax1.annotate(text, xy=(x_txt, 1.0), xycoords=ax1.get_xaxis_transform(),
                            xytext=(0, -14), textcoords="offset points", ha="center",
                            va="top", fontsize=8, fontweight="bold", color=TEXT_DARK,
                            zorder=12, annotation_clip=False,
                            bbox=dict(boxstyle="round,pad=0.2", fc=th.PLOT["axes"],
                                      ec=NOISE_COL, alpha=0.9, lw=0.8)))
    return out
