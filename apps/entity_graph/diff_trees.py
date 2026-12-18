"""Overlay two versions of a tree, saved as JSON, to show what changed.

Usage: uv run python apps/entity_graph/diff_trees.py OUT OLD.json NEW.json [TITLE] [--repo DIR ...]

OLD.json and NEW.json come from build_how_tree.py or build_tree.py run
with an OUT ending in ``.json``. OUT ending in ``.json`` gets the overlaid
tree (for merge_views.py); otherwise a standalone page. Each ``--repo``
names a local checkout to read the git diff from, so every change also
carries its own lines of it (emc2p.entity_graph.add_inline_diffs). See
emc2p.entity_graph.diff_trees.

Components
----------
- how: How are two saved versions of a hierarchy compared from the command line?
- how_parent: emc2p_change_views
"""
import json
import sys
from pathlib import Path

from emc2p.entity_graph import add_inline_diffs, diff_trees, mark_how_only, render_tree_html

if __name__ == "__main__":
    args, repos = [], []
    it = iter(sys.argv[1:])
    for a in it:
        (repos.append(next(it)) if a == "--repo" else args.append(a))
    sys.argv[1:] = args
    out, old, new = sys.argv[1], sys.argv[2], sys.argv[3]
    tree = diff_trees(json.loads(Path(old).read_text()), json.loads(Path(new).read_text()))
    if repos:
        mark_how_only(add_inline_diffs(tree, repos))
    counts = {c: sum(1 for n in tree["nodes"].values() if n.get("change") == c) for c in ("added", "removed", "changed")}
    Path(out).write_text(json.dumps(tree, default=str) if out.endswith(".json")
                         else render_tree_html(tree, sys.argv[4] if len(sys.argv) > 4 else "Changes"))
    print(f"wrote {out} ({', '.join(f'{v} {k}' for k, v in counts.items())})")
