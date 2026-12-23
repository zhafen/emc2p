"""Build the drill-down tree of a story-simulator world save's entities, filterable by component.

Usage: uv run python apps/entity_graph/build_registry_tree.py [--builtins FILE] OUT SAVE_DIR

Reads the save's current state (``SAVE_DIR/world/``, else
``world_history/``, else every YAML under SAVE_DIR, e.g. a never-opened
save's ``scenario.yaml``) together with story-simulator's component
schemas (``--builtins``, default ``manifest/builtins.yaml`` next to the
save's ``data/`` directory). Each top-level entity hangs under one root
named after the save directory; nested YAML keys (``parent`` rows) nest
below it. Every node carries all its components, and the tree is marked
``filters: ["component"]`` so the viewer offers a component filter. An
OUT ending in ``.json`` gets the tree itself, for merge_views.py.

Components
----------
- how: How does the active world's current state become a page filtered by component?
- how_parent: emc2p_multi_view_pages
"""
import json
import sys
from pathlib import Path

import yaml

from emc2p.entity_graph import registry_to_tree, render_tree_html
from emc2p.entity_graph.source_links import add_source_urls
from emc2p.registrar import Registrar

_YAML = ("*.yaml", "*.yml")


def save_sources(save_dir: str | Path) -> list[Path]:
    """The YAML files holding a save's current state.

    Mirrors story-simulator's ``start_world`` loader (exactly one source,
    never a mix) except that the collapsed ``world/`` export comes first,
    since this view shows current state rather than every past row.

    Components
    ----------
    - how: How is the single origin of the current state chosen?
    - how_parent: build_registry_tree
    """
    save = Path(save_dir)
    for d in (save / "world", save / "world_history", save):
        found = sorted(f for p in _YAML for f in d.rglob(p)) if d.is_dir() else []
        if found:
            return found
    raise FileNotFoundError(f"no YAML files under {save}")


def top_level_keys(files: list[Path]) -> list[str]:
    """Top-level entity keys of the EC files, in file order, without repeats.

    Components
    ----------
    - how: How are the outermost entities of a save found?
    - how_parent: build_registry_tree
    """
    keys: list[str] = []
    for f in files:
        data = yaml.safe_load(f.read_text()) or {}
        keys += [str(k) for k in data if str(k) not in keys]
    return keys


def world_tree(save_dir: str | Path, builtins: str | Path | None = None) -> dict:
    """The save's entities as a drill-down tree under a root named after the save.

    Components
    ----------
    - how: How are a save's entities and every component on each laid out for browsing?
    - how_parent: build_registry_tree
    """
    save = Path(save_dir)
    files = save_sources(save)
    builtins = Path(builtins) if builtins else save.resolve().parent.parent / "manifest" / "builtins.yaml"
    registry = Registrar.from_manifest(([str(builtins)] if builtins.exists() else []) + [str(f) for f in files]).registry
    tree = add_source_urls(registry, registry_to_tree(registry, root=top_level_keys(files), child_noun="node"))
    nodes, root = tree["nodes"], tree["root"]
    if root != "__tree_root__":  # one top-level entity: still give the save its own root
        nodes["__tree_root__"] = dict(nodes[root], name="", children=[root], components={}, open_questions=0,
                                      description=None, question=None, note=None, location=None, path=None,
                                      source_url=None)
        tree["root"] = root = "__tree_root__"
    # A top-level YAML key can still name a parent (``- parent: olympus``): keep it under that parent only.
    nested = {c for i, n in nodes.items() if i != root for c in n["children"]}
    nodes[root]["children"] = [c for c in nodes[root]["children"] if c not in nested]
    src = files[0].parent if len(files) == 1 else save
    nodes[root].update(name=f"{save.resolve().name} (world registry)", location=str(src),
                       description=f"Current state of the {save.resolve().name} world save, read from {src}.")
    tree["filters"] = ["component"]
    return tree


if __name__ == "__main__":
    args = sys.argv[1:]
    builtins = None
    if "--builtins" in args:
        i = args.index("--builtins")
        builtins = args.pop(i + 1)
        args.pop(i)
    out, save_dir = args
    tree = world_tree(save_dir, builtins)
    Path(out).write_text(json.dumps(tree, default=str) if out.endswith(".json")
                         else render_tree_html(tree, f"{Path(save_dir).resolve().name} registry"))
    print(f"wrote {out} ({len(tree['nodes']) - 1} entities)")
