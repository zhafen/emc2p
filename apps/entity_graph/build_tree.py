"""Build the drill-down viewer for any entity hierarchy, e.g. conversation topics.

Usage: uv run python apps/entity_graph/build_tree.py [--relation R] [--subtitle C] [--noun N] [--title T]
           OUT.html ROOTS MANIFEST_DIR [MANIFEST_DIR ...]

--relation is the component linking a child to its parent (default
``parent``, which nested YAML keys produce). --subtitle names a component
whose latest text is shown under each node, --noun labels a node's
children (default "child"), --title the page. ROOTS is as for
build_how_tree.py (``-`` for every parentless entity with children), and
``py:DIR`` paths expand the same way. An OUT ending in ``.json`` gets the
tree itself, for build_commons.py. Each node links to its YAML (or code)
source on GitHub.

Components
----------
- how: How is a drill-down page for any entity hierarchy made from the command line?
- how_parent: emc2p_drilldown_trees
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from build_how_tree import expand  # noqa: E402

from emc2p.entity_graph import registry_to_tree, render_tree_html  # noqa: E402
from emc2p.entity_graph.source_links import add_source_urls  # noqa: E402
from emc2p.registrar import Registrar  # noqa: E402

if __name__ == "__main__":
    args = sys.argv[1:]
    opts = {"--relation": "parent", "--subtitle": None, "--noun": "child", "--title": "Tree"}
    for flag in list(opts):
        if flag in args:
            i = args.index(flag)
            opts[flag] = args.pop(i + 1)
            args.pop(i)
    out, root, manifests = args[0], args[1], expand(args[2:])
    registry = Registrar.from_manifest(manifests).registry
    tree = add_source_urls(registry, registry_to_tree(registry, relation=opts["--relation"],
                                                      root=None if root == "-" else root.split(","),
                                                      subtitle=opts["--subtitle"], child_noun=opts["--noun"]))
    Path(out).write_text(json.dumps(tree, default=str) if out.endswith(".json") else render_tree_html(tree, opts["--title"]))
    print(f"wrote {out} ({len(tree['nodes'])} nodes)")
