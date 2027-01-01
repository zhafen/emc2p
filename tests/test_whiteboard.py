"""Tests for emc2p/entity_graph/whiteboard.py: what a small drawing becomes, and what stops a build.

Components
----------
- how: How is the drawing of free boxes checked?
- how_parent: emc2p.entity_graph.whiteboard.read_board
"""
import pytest

from emc2p.entity_graph.whiteboard import read_board, render_board

pytestmark = pytest.mark.slow

COMMONS = "<title>x</title><style>:root { --line: teal; }</style>"


def test_boxes_labels_and_lines(tmp_path):
    drawing = tmp_path / "garden.yaml"
    drawing.write_text("""
beds:
    - box_title: Beds & paths
    - box_line: dig in spring
    - box_line: mulch in autumn
    - box_status: {value: Dug, tone: good}
    - position: {x: 150, y: 80}
    - connects_to: pond
pond:
    - box_title: Pond
    - position: {x: 420, y: 260}
outside:
    - group_label: Outside
    - position: {x: 130, y: 20}
""")
    page = render_board(*read_board(drawing), "Garden", COMMONS)
    assert "<title>Garden</title>" in page and "--line: teal" in page
    assert page.count('class="at box"') == 2 and page.count('class="at group"') == 1
    assert "Beds &amp; paths</b><p>dig in spring</p><p>mulch in autumn</p>" in page
    assert 'data-tone="good"' in page and '<p class="status">Dug</p>' in page
    assert '<line x1="150" y1="80" x2="420" y2="260"/>' in page


def test_a_box_without_a_position_stops_the_build(tmp_path):
    drawing = tmp_path / "garden.yaml"
    drawing.write_text("beds:\n    - box_title: Beds\n    - connects_to: pond\npond:\n    - box_title: Pond\n    - position: {x: 5, y: 9}\n")
    with pytest.raises(ValueError, match="has no position"):
        read_board(drawing)
