# -*- coding: utf-8 -*-
"""
ecg.core.chart_themes
---------------------
The colour themes of the charts: on screen (PyQtGraph) and in the exported
figures (Matplotlib) alike. The interface itself (backgrounds, buttons, the
red of the actions) does not change with them.

A theme fills the same colour slots the charts read:

* ``blue`` -- the RR intervals and what comes from them (Poincaré, RR
  histogram, LF band), the first (reference) segment of a comparison;
* ``orange`` -- warnings and flagged beats, the second segment;
* ``green`` -- what is up to date or within range, the third segment;
* ``red`` -- R peaks, thresholds, decelerations, the sixth segment;
* ``purple`` -- the filtered trace, the entropy and the HF band, the fourth
  segment;
* ``teal``, ``pink``, ``amber`` -- the further series of the figures (the
  fifth segment is teal);
* ``ink`` -- the ECG trace (None: the text colour of the interface).

Each theme gives its colours for a white page. resolved() makes every slot
readable on the background it is drawn on: a colour lighter than 3:1 on
white is darkened (same hue), and on a dark background each is lightened
until it reads at 3:1. The darker / lighter shades the figures use (e.g.
ORANGE_DARK, GREEN_MID) are derived from the slot, then made readable the
same way.

"Classic" is the app's own colours: no slot is overridden.
"""
from __future__ import annotations

import colorsys
from dataclasses import dataclass, field
from typing import Optional

SLOTS: "tuple[str, ...]" = ("blue", "orange", "green", "red", "purple", "teal", "pink",
                            "amber")
DEFAULT = "Classic"
MIN_CONTRAST = 3.0          # WCAG 2.1 for graphics: a mark against its background
DARK_LIFT = 0.13            # the lightness the figures' accents gain on a dark page


@dataclass(frozen=True)
class ChartTheme:
    name: str
    description: str
    colors: "dict[str, str]" = field(default_factory=dict)   # slot -> #RRGGBB (on white)
    ink: "Optional[str]" = None                               # the ECG trace


def _t(name: str, description: str, blue: str, orange: str, green: str, red: str,
       purple: str, teal: str, pink: str, amber: str,
       ink: "Optional[str]" = None) -> ChartTheme:
    return ChartTheme(name, description, dict(blue=blue, orange=orange, green=green, red=red,
                                              purple=purple, teal=teal, pink=pink,
                                              amber=amber), ink)


THEMES: "dict[str, ChartTheme]" = {t.name: t for t in (
    ChartTheme(DEFAULT, "The app's own colours: blue RR, red R peaks, purple filtered trace"),
    _t("Okabe-Ito", "Colour-blind safe (Okabe & Ito 2008), the reference for figures",
       "#0072B2", "#E69F00", "#009E73", "#D55E00", "#CC79A7", "#56B4E9", "#C0538F",
       "#F0E442"),
    _t("Tol Bright", "Paul Tol's bright scheme, colour-blind safe",
       "#4477AA", "#CCBB44", "#228833", "#EE6677", "#AA3377", "#66CCEE", "#EE99AA",
       "#DDAA33"),
    _t("Tol Vibrant", "Paul Tol's vibrant scheme, colour-blind safe",
       "#0077BB", "#EE7733", "#009988", "#CC3311", "#AA4499", "#33BBEE", "#EE3377",
       "#DDAA33"),
    _t("Tol Muted", "Paul Tol's muted scheme, colour-blind safe, soft",
       "#332288", "#DDCC77", "#117733", "#CC6677", "#AA4499", "#44AA99", "#882255",
       "#999933"),
    _t("Tol High Contrast", "Paul Tol's high-contrast scheme: reads in grey print too",
       "#004488", "#DDAA33", "#228833", "#BB5566", "#AA3377", "#009988", "#EE3377",
       "#997700"),
    _t("Tableau 10", "Tableau's default categories, balanced and familiar",
       "#4E79A7", "#F28E2B", "#59A14F", "#E15759", "#B07AA1", "#76B7B2", "#FF9DA7",
       "#EDC948"),
    _t("Matplotlib", "Matplotlib's tab10, as most Python figures",
       "#1F77B4", "#FF7F0E", "#2CA02C", "#D62728", "#9467BD", "#17BECF", "#E377C2",
       "#BCBD22"),
    _t("ColorBrewer Set1", "Strong, saturated categories (ColorBrewer)",
       "#377EB8", "#FF7F00", "#4DAF4A", "#E41A1C", "#984EA3", "#1B9E9E", "#F781BF",
       "#D4B000"),
    _t("ColorBrewer Dark2", "Deep, print-friendly categories (ColorBrewer)",
       "#1F78B4", "#D95F02", "#66A61E", "#C0392B", "#7570B3", "#1B9E77", "#E7298A",
       "#E6AB02"),
    _t("ColorBrewer Set2", "Soft categories, easy on the eye (ColorBrewer)",
       "#8DA0CB", "#FC8D62", "#A6D854", "#E5786D", "#B39DDB", "#66C2A5", "#E78AC3",
       "#FFD92F"),
    _t("IBM", "IBM Design's colour-blind safe palette",
       "#648FFF", "#FE6100", "#24A148", "#DA1E28", "#785EF0", "#009D9A", "#DC267F",
       "#FFB000"),
    _t("Blue-Orange", "No red / green pairs: safe for deuteranopia and protanopia",
       "#1F5FBF", "#E07B00", "#00A3A3", "#B2182B", "#5E3C99", "#4393C3", "#D6604D",
       "#FDB863"),
    _t("Viridis", "Perceptual colours along viridis / inferno",
       "#3B528B", "#F98E09", "#5EC962", "#BC3754", "#440154", "#21918C", "#DD513A",
       "#FDE725"),
    _t("Solarized", "Ethan Schoonover's Solarized accents",
       "#268BD2", "#CB4B16", "#859900", "#DC322F", "#6C71C4", "#2AA198", "#D33682",
       "#B58900"),
    _t("Nord", "The cool, muted Nord accents",
       "#5E81AC", "#D08770", "#A3BE8C", "#BF616A", "#B48EAD", "#88C0D0", "#C0748A",
       "#EBCB8B", ink="#2E3440"),
    _t("Ocean", "Deep blues and teals, a coral for the alerts",
       "#0B5394", "#F4A261", "#2A9D8F", "#E76F51", "#5E548E", "#138D90", "#D6336C",
       "#E9C46A", ink="#0B2545"),
    _t("Forest", "Greens and earth tones",
       "#1D3557", "#CA6702", "#2D6A4F", "#9B2226", "#6A4C93", "#40916C", "#AE2012",
       "#EE9B00", ink="#1B2A1F"),
    _t("Sunset", "Warm reds and oranges, a blue for the RR",
       "#277DA1", "#F3722C", "#90BE6D", "#F94144", "#577590", "#43AA8B", "#C9184A",
       "#F8961E"),
    _t("Pastel", "Light, soft colours (darkened to stay readable on white)",
       "#7EA8D8", "#F2B279", "#8CC59A", "#E99393", "#B49BD8", "#7CC6C6", "#EBA6C9",
       "#E8D17F"),
    _t("Vivid", "Saturated colours for slides and posters",
       "#0050FF", "#FF7A00", "#00A63E", "#E8002D", "#8A2BE2", "#00A8A8", "#FF2D95",
       "#FFB300"),
    _t("Print", "Greys only, for black-and-white printing: series apart by shade",
       "#1A1A1A", "#8F8F8F", "#4D4D4D", "#6E6E6E", "#333333", "#808080", "#5E5E5E",
       "#9A9A9A", ink="#000000"),
)}


def names() -> "list[str]":
    return list(THEMES)


def get(name: "Optional[str]") -> ChartTheme:
    return THEMES.get(name or DEFAULT, THEMES[DEFAULT])


# ── colour arithmetic (no Qt: the figure code runs without it) ────────
def _rgb(hex_color: str) -> "tuple[float, float, float]":
    h = hex_color.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))   # type: ignore[return-value]


def _hex(r: float, g: float, b: float) -> str:
    return "#{:02X}{:02X}{:02X}".format(*(int(round(min(1.0, max(0.0, v)) * 255))
                                          for v in (r, g, b)))


def luminance(hex_color: str) -> float:
    """WCAG relative luminance."""
    def lin(c: float) -> float:
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = _rgb(hex_color)
    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)


def contrast(a: str, b: str) -> float:
    la, lb = luminance(a), luminance(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


def shade(hex_color: str, delta_l: float) -> str:
    """*hex_color* with its HLS lightness moved by *delta_l*."""
    h, l, s = colorsys.rgb_to_hls(*_rgb(hex_color))
    return _hex(*colorsys.hls_to_rgb(h, min(1.0, max(0.0, l + delta_l)), s))


def readable_on(hex_color: str, bg: str, ratio: float = MIN_CONTRAST) -> str:
    """*hex_color*, darkened (light *bg*) or lightened (dark *bg*) in steps
    of lightness until it reads at *ratio* on *bg*."""
    if contrast(hex_color, bg) >= ratio:
        return hex_color
    step = 0.02 if luminance(bg) < 0.5 else -0.02
    c = hex_color
    for _ in range(60):
        c = shade(c, step)
        if contrast(c, bg) >= ratio:
            break
    return c


def resolved(name: "Optional[str]", is_dark: bool, bg: str) -> "dict[str, str]":
    """The slots of theme *name* as drawn on *bg* ({} for Classic): on a
    dark page each is lifted first (as the figures' accents), then every
    slot is made readable (3:1) on *bg*."""
    theme = get(name)
    out: "dict[str, str]" = {}
    for slot, color in theme.colors.items():
        c = shade(color, DARK_LIFT) if is_dark else color
        out[slot] = readable_on(c, bg)
    if theme.ink:
        out["ink"] = readable_on(theme.ink if not is_dark else "#F2F2F7", bg, 4.5)
    return out


# The figures' named colours (ecg.app.theme) derived from the slots: each
# name, its slot and the lightness shift of its shade.
FIGURE_NAMES: "dict[str, tuple[str, float]]" = {
    "BLUE": ("blue", 0.0), "BLUE_DARK": ("blue", -0.10), "BLUE_HOVER": ("blue", -0.14),
    "BLUE_MID": ("blue", 0.08), "BLUE_DEEP": ("blue", -0.20),
    "ORANGE": ("orange", 0.0), "ORANGE_DARK": ("orange", -0.10),
    "ORANGE_DEEP": ("orange", -0.18), "CORAL": ("orange", 0.06),
    "AMBER": ("amber", 0.0), "AMBER_DARK": ("amber", -0.10),
    "GREEN": ("green", 0.0), "GREEN_DARK": ("green", -0.10), "GREEN_MID": ("green", 0.06),
    "RED": ("red", 0.0), "RED_DARK": ("red", -0.12), "RED_MID": ("red", 0.04),
    "RED_LIGHT": ("red", 0.10),
    "PURPLE": ("purple", 0.0), "PURPLE_DARK": ("purple", -0.10),
    "PURPLE_LIGHT": ("purple", 0.10),
    "TEAL": ("teal", 0.0), "TEAL_DARK": ("teal", -0.10), "CYAN": ("teal", 0.06),
    "CYAN_BRIGHT": ("teal", 0.12),
    "PINK": ("pink", 0.0),
}


def figure_colors(name: "Optional[str]", is_dark: bool, bg: str) -> "dict[str, str]":
    """The figures' named colours for theme *name* on *bg* ({} for Classic:
    the figures keep their own)."""
    theme = get(name)
    if not theme.colors:
        return {}
    out = {}
    for fig_name, (slot, dl) in FIGURE_NAMES.items():
        c = shade(theme.colors[slot], dl)
        if is_dark:
            c = shade(c, DARK_LIFT)
        out[fig_name] = readable_on(c, bg)
    return out


def swatches(name: "Optional[str]") -> "list[str]":
    """The colours to show for theme *name* (its slots on white, in order);
    Classic's are the app's own (given by the caller)."""
    theme = get(name)
    return [readable_on(theme.colors[s], "#FFFFFF") for s in SLOTS] if theme.colors else []


__all__ = ["ChartTheme", "DEFAULT", "FIGURE_NAMES", "SLOTS", "THEMES", "contrast",
           "figure_colors", "get", "names", "readable_on", "resolved", "swatches"]
