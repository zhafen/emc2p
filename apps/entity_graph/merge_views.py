"""Combine trees saved as JSON into one drill-down page with a view switch.

Usage: uv run python apps/entity_graph/merge_views.py OUT.html TITLE LABEL=TREE.json [LABEL=TREE.json ...] [LABEL=PAGE.html ...]

Each TREE.json comes from build_tree.py or build_how_tree.py run with an
OUT ending in ``.json``; LABEL names its tab. A LABEL=PAGE.html adds a tab
that opens that page (a relative link, for a page published alongside).

Components
----------
- how: How do separately built hierarchies end up behind one switch?
- how_parent: emc2p_multi_view_pages
"""
import json
import sys
from pathlib import Path

from emc2p.entity_graph import render_trees_html

if __name__ == "__main__":
    out, title, specs = sys.argv[1], sys.argv[2], sys.argv[3:]
    pairs = [s.split("=", 1) for s in specs]
    views = [(label, json.loads(Path(path).read_text())) for label, path in pairs if not path.endswith(".html")]
    pages = [(label, path) for label, path in pairs if path.endswith(".html")]
    Path(out).write_text(render_trees_html(views, title, pages))
    counts = ", ".join(f"{label}: {len(tree['nodes'])} nodes" for label, tree in views)
    print(f"wrote {out} ({counts})")
