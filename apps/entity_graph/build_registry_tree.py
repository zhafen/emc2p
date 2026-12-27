"""Build the drill-down tree of a story-simulator world save's entities, filterable by component.

Usage: uv run python apps/entity_graph/build_registry_tree.py [--builtins FILE] [--hide ROWS]... OUT SAVE_DIR

A thin command line over emc2p.entity_graph.registry_view.world_tree:
the save's current state (``SAVE_DIR/world/``, else ``world_history/``,
else every YAML under SAVE_DIR) with story-simulator's component schemas
(``--builtins``, default ``manifest/builtins.yaml`` next to the save's
``data/`` directory), one node per entity under a root named after the
save. An OUT ending in ``.json`` gets the tree itself, for build_commons.py
(the topics page's World registry tab); any other OUT a page of its own.
``--hide pending_resolution`` or ``--hide speech.type=whisper`` leaves such
rows out (world_tree's ``hide``). Either way the shared registry data viewer (data_viewer.js) draws it.

Components
----------
- how: How does the active world's current state become a page filtered by component?
- how_parent: emc2p_multi_view_pages
"""
import json
import sys
from pathlib import Path

from emc2p.entity_graph import render_tree_html
from emc2p.entity_graph.registry_view import save_sources, top_level_keys, world_tree  # noqa: F401  (re-exported)

if __name__ == "__main__":
    args = sys.argv[1:]
    builtins = None
    if "--builtins" in args:
        i = args.index("--builtins")
        builtins = args.pop(i + 1)
        args.pop(i)
    hide = []
    while "--hide" in args:
        i = args.index("--hide")
        hide.append(args.pop(i + 1))
        args.pop(i)
    out, save_dir = args
    tree = world_tree(save_dir, builtins, tuple(hide))
    Path(out).write_text(json.dumps(tree, default=str) if out.endswith(".json")
                         else render_tree_html(tree, f"{Path(save_dir).resolve().name} registry"))
    print(f"wrote {out} ({len(tree['nodes']) - 1} entities)")
