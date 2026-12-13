"""Overlay two versions of a tree, saved as JSON, to show what changed.

Usage: uv run python apps/entity_graph/diff_trees.py OUT OLD.json NEW.json [TITLE]

OLD.json and NEW.json come from build_how_tree.py or build_tree.py run
with an OUT ending in ``.json``. OUT ending in ``.json`` gets the overlaid
tree (for merge_views.py); otherwise a standalone page. See
emc2p.entity_graph.diff_trees.

Components
----------
- how: How are two saved versions of a hierarchy compared from the command line?
- how_parent: emc2p_visualization
"""
import json
import sys
from pathlib import Path

from emc2p.entity_graph import diff_trees, render_tree_html

if __name__ == "__main__":
    out, old, new = sys.argv[1], sys.argv[2], sys.argv[3]
    tree = diff_trees(json.loads(Path(old).read_text()), json.loads(Path(new).read_text()))
    counts = {c: sum(1 for n in tree["nodes"].values() if n.get("change") == c) for c in ("added", "removed", "changed")}
    Path(out).write_text(json.dumps(tree, default=str) if out.endswith(".json")
                         else render_tree_html(tree, sys.argv[4] if len(sys.argv) > 4 else "Changes"))
    print(f"wrote {out} ({', '.join(f'{v} {k}' for k, v in counts.items())})")
