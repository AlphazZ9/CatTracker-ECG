"""Chart colour themes (ecg.core.chart_themes): about twenty, each readable
on the light and the dark backgrounds, the segments of a comparison told
apart, Classic the app's own colours."""
import itertools

import pytest

from ecg.core import chart_themes as ct

LIGHT_BG, DARK_BG = "#FFFFFF", "#1C1C1E"


def test_about_twenty_themes_each_with_every_slot():
    assert len(ct.names()) >= 20 and ct.names()[0] == ct.DEFAULT
    assert ct.get(ct.DEFAULT).colors == {}
    for name in ct.names()[1:]:
        assert set(ct.get(name).colors) == set(ct.SLOTS), name
        assert ct.get(name).description
    assert ct.get("no such theme").name == ct.DEFAULT and ct.get(None).name == ct.DEFAULT


@pytest.mark.parametrize("name", ct.names())
@pytest.mark.parametrize("is_dark,bg", [(False, LIGHT_BG), (True, DARK_BG)])
def test_every_colour_reads_at_3_to_1_on_its_background(name, is_dark, bg):
    colors = list(ct.resolved(name, is_dark, bg).values())
    colors += list(ct.figure_colors(name, is_dark, bg).values())
    for c in colors:
        assert ct.contrast(c, bg) >= ct.MIN_CONTRAST - 1e-9, (name, c)


@pytest.mark.parametrize("name", [n for n in ct.names() if n not in (ct.DEFAULT, "Print")])
@pytest.mark.parametrize("is_dark,bg", [(False, LIGHT_BG), (True, DARK_BG)])
def test_the_segments_of_a_comparison_stay_apart(name, is_dark, bg):
    f = ct.figure_colors(name, is_dark, bg)
    seg = [f[k] for k in ("BLUE", "ORANGE_DARK", "GREEN", "PURPLE", "TEAL", "RED")]

    def dist(a, b):
        return sum((x - y) ** 2 for x, y in zip(ct._rgb(a), ct._rgb(b))) ** 0.5
    assert min(dist(a, b) for a, b in itertools.combinations(seg, 2)) > 0.07, name


def test_the_contrast_helpers():
    assert ct.contrast("#000000", "#FFFFFF") == pytest.approx(21.0)
    pale = "#FFE680"
    assert ct.contrast(pale, LIGHT_BG) < 3
    dark = ct.readable_on(pale, LIGHT_BG)
    assert ct.contrast(dark, LIGHT_BG) >= 3 and ct.luminance(dark) < ct.luminance(pale)
    navy = "#1A1A60"
    light = ct.readable_on(navy, DARK_BG)
    assert ct.contrast(light, DARK_BG) >= 3 and ct.luminance(light) > ct.luminance(navy)
