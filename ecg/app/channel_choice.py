"""Channel choice when a recording is opened: no channel name is assumed (the
app used to look for one called "ECG"). The file's channels are listed
(ecg.io.loaders.list_channel_choices), the analysable ones to pick from (the
one that looks most like an ECG on top), the others greyed out with the
reason they cannot be analysed. The texts and the pre-selection, without any
interface code (the dialog: ecg.qt.dialogs.channel_dialog). From Tom ECG
Analysis (channel_dialog.py)."""
from __future__ import annotations

from typing import Optional

# ECG-likeness (loaders._ecg_likeness) above which a channel is said to look
# like an ECG: a mouse ECG scores 100+ on 20 s, other signals 0-5.
ECG_LIKE_SCORE = 20.0


def _fmt_duration(s: "Optional[float]") -> str:
    if s is None:
        return ""
    if s >= 3600:
        return f"{int(s // 3600)} h {int(s % 3600 // 60):02d} min"
    if s >= 60:
        return f"{int(s // 60)} min {int(round(s % 60)):02d} s"
    return f"{s:.1f} s"


def describe(entry: dict) -> str:
    """One line of what the channel holds: rate, duration, ECG look."""
    parts = []
    if entry.get("fs"):
        parts.append(f"{entry['fs']:g} Hz")
    else:
        parts.append(f"{entry['n']:,} samples (rate not in the file)")
    dur = _fmt_duration(entry.get("duration_s"))
    if dur:
        parts.append(dur)
    if not entry.get("analysable"):
        parts.append(f"cannot be analysed: {entry.get('reason') or '?'}")
    elif entry.get("ecg_score", 0.0) >= ECG_LIKE_SCORE:
        parts.append("looks like an ECG")
    return "  ·  ".join(parts)


def preselect(choices: "list[dict]", current: str = "") -> "Optional[str]":
    """The channel ticked when the dialog opens: the one entered in the
    Channel field when the file has it (same rig as the last file), else the
    first analysable (the most ECG-like)."""
    ok = [c["name"] for c in choices if c.get("analysable")]
    cur = (current or "").strip().lower()
    for name in ok:
        if cur and name.lower() == cur:
            return name
    return ok[0] if ok else None


# The experiment list of the channel window (one window at open, not two;
# Tom ECG Analysis 6.5.0): no experiment, one of this computer's, or a new
# one (the experiment dialog opens after).
EXP_NONE = "No experiment (isolated recording)"
EXP_NEW = "New experiment…"


def experiment_values(experiments: "list") -> "list[str]":
    """The entries of the Experiment list: the known ones (last used first),
    then no experiment and a new one."""
    return [e.label for e in experiments] + [EXP_NONE, EXP_NEW]


def experiment_pick(experiments: "list", current: str = "") -> str:
    """The entry shown first: the recording's experiment, else the last
    used, else no experiment."""
    cur = (current or "").strip().casefold()
    for e in experiments:
        if cur and e.name.strip().casefold() == cur:
            return e.label
    if experiments and not cur:
        return experiments[0].label
    return EXP_NONE
