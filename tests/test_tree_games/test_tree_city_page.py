"""What the Tree city builder's page (emc2p/tree_games/tree_city.html) promises without a browser: its colours
and its wording. How a game goes is checked in test_tree_city_play.py.

Components
----------
- how: How are the palette and the wording of the city-building page checked without a browser?
- how_parent: emc2p_tree_city_builder
"""

import re
from pathlib import Path

PAGE = Path(__file__).resolve().parents[2] / "emc2p" / "tree_games" / "tree_city.html"

# The 46 colours of the Apollo palette (lospec.com/palette-list/apollo).
APOLLO = set("""
172038 253a5e 3c5e8b 4f8fba 73bed3 a4dddb 19332d 25562e 468232 75a743 a8ca58 d0da91
4d2b32 7a4841 ad7757 c09473 d7b594 e7d5b3 341c27 602c2c 884b2b be772b de9e41 e8c170
241527 411d31 752438 a53030 cf573c da863e 1e1d39 402751 7a367b a23e8c c65197 df84a5
090a14 10141f 151d28 202e37 394a50 577277 819796 a8b5b2 c7cfcc ebede9
""".split())


def test_every_colour_of_the_page_is_of_the_apollo_palette():
    page = PAGE.read_text()
    hexes = {h.lower() for h in re.findall(r"#([0-9a-fA-F]{6}|[0-9a-fA-F]{3})\b", page)}
    assert hexes and hexes <= APOLLO
    for r, g, b in re.findall(r"rgba?\((\d+)[ ,]+(\d+)[ ,]+(\d+)", page):
        assert f"{int(r):02x}{int(g):02x}{int(b):02x}" in APOLLO
    assert "color-mix" not in page and not re.search(r"\b(white|black)\b\s*[;)]", page)


def test_the_page_keeps_no_score_against_the_graph():
    text = PAGE.read_text().lower()
    for gone in ("first try", "misses", "not earned", "tried, not here", '"later"', '"shown"'):
        assert gone not in text
    for kept in ("i'd build it here", "i'd put it here", "zoom in", "whole city", "your changes", "copy all", "rerender", "tree-games.settings.v1", "treehouse-builder.v1"):
        assert kept in text
    assert "treehouse" not in text.replace("treehouse-builder.v1", "")  # the earlier name stays only where progress is kept


def test_the_page_meets_the_rules_for_a_published_page():
    page = PAGE.read_text()
    assert re.match(r'<!DOCTYPE html>\s*<html[^>]*>\s*<head>\s*<meta charset="utf-8">\s*<title>[^<]+</title>\s*'
                    r'<meta name="claude:search" content="[^"]{80,}">\s*<meta name="viewport"', page)
    assert not re.search(r"\b(alert|confirm|prompt)\(", page)
    assert not re.search(r'(src|href)="https?:', page) and "@import" not in page and "url(" not in page
