"""Build the drill-down how-chain viewer from a registry's how/how_parent components.

Usage: uv run python apps/entity_graph/build_how_tree.py OUT.html [--builtins DIR] ROOTS MANIFEST_DIR [MANIFEST_DIR ...]

ROOTS is one root entity key, several joined by commas, or ``-`` for every
parentless entity with children. Pass every project's manifest/code
directories together to get one joined graph. An OUT ending in ``.json``
gets the tree itself, for build_commons.py. ``--builtins`` names the
builtins directory to load instead of this checkout's own, for the graph of
another version of emc2p. Each node links to its source
on GitHub at the commit each repository's checkout is at.

Components
----------
- how: How is a how graph built from the command line?
- how_parent: emc2p_how_tree_views
"""
import json
import sys
from pathlib import Path

from emc2p.dataflows.etl import load_manifest
from emc2p.entity_graph import registry_to_how_tree, render_how_tree_html
from emc2p.entity_graph.source_links import add_images, add_source_urls
from emc2p.registrar import Registrar



def expand(args: list[str]) -> list[str]:
    """Paths for ``Registrar.from_manifest``, with each ``py:DIR`` expanded to its Python files."""
    out = []
    for a in args:
        if not Path(a.removeprefix("py:")).exists():
            print(f"skipping missing path: {a}", file=sys.stderr)  # e.g. an older checkout without it
            continue
        if a.startswith("py:"):
            out += sorted(str(p) for p in Path(a[3:]).rglob("*.py") if "__pycache__" not in p.parts)
        else:
            out.append(a)
    return out


if __name__ == "__main__":
    args = sys.argv[1:]
    if "--builtins" in args:
        i = args.index("--builtins")
        load_manifest._BUILTINS_DIRS[0] = ("builtins", Path(args[i + 1]).resolve(strict=True))
        del args[i:i + 2]
    out, root, manifests = args[0], args[1], expand(args[2:])
    registry = Registrar.from_manifest(manifests).registry
    tree = registry_to_how_tree(registry, root=None if root == "-" else root.split(","))
    tree = add_images(registry, add_source_urls(registry, tree))
    Path(out).write_text(json.dumps(tree, default=str) if out.endswith(".json") else render_how_tree_html(tree))
    print(f"wrote {out} ({len(tree['nodes'])} nodes)")
