"""Find the changes that only add or move how-graph data and check them off as viewed, once.

Usage: uv run python apps/entity_graph/mark_viewed_once.py CHANGES.json [NAME]

CHANGES.json is a change tree with inline diffs (diff_trees.py --repo ...),
rewritten in place. The changes found go in the tree's ``viewed_once``
(NAME, default the date, and each change's signature); the page checks those
off once per viewer and never again, so changes made later stay unchecked.
Re-run it, with a new NAME, for another one-time pass.

Components
----------
- how: How are the changes that only add or move how-graph data checked off once, by hand?
- how_parent: emc2p_change_code_views
"""
import datetime
import json
import sys
from pathlib import Path

from emc2p.entity_graph import mark_how_only

if __name__ == "__main__":
    path = Path(sys.argv[1])
    name = sys.argv[2] if len(sys.argv) > 2 else datetime.date.today().isoformat()
    tree = mark_how_only(json.loads(path.read_text()))
    ids = {}
    for i, n in tree["nodes"].items():
        if n.pop("how_only", False):
            ids[i] = n.get("change_sig") or n["change"]
    tree["viewed_once"] = {"name": name, "ids": ids}
    path.write_text(json.dumps(tree, default=str))
    print(f"{path}: {len(ids)} changes to check off once ({name})")
