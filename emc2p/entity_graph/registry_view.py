"""A world save's entities as the registry data viewer's tree: one node per entity, filterable by component.

The topics page's World registry tab is this tree, drawn by the shared
data viewer (data_viewer.js) inside how_tree.html.

Components
----------
- how: How do a registry's current entities become browsable one by one, filterable by component?
- how_parent: emc2p_multi_view_pages
"""

from __future__ import annotations

from pathlib import Path

import yaml

from .drilldown_trees import registry_to_tree
from .source_links import add_images, add_source_urls

_YAML = ("*.yaml", "*.yml")


def save_sources(save_dir: str | Path) -> list[Path]:
    """The YAML files holding a save's current state.

    Mirrors story-simulator's ``start_world`` loader (exactly one source,
    never a mix) except that the collapsed ``world/`` export comes first,
    since this view shows current state rather than every past row.

    Components
    ----------
    - how: How is the single origin of the current state chosen?
    - how_parent: registry_view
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
    - how_parent: registry_view
    """
    keys: list[str] = []
    for f in files:
        data = yaml.safe_load(f.read_text()) or {}
        keys += [str(k) for k in data if str(k) not in keys]
    return keys


def world_tree(save_dir: str | Path, builtins: str | Path | None = None, hide: tuple[str, ...] = ()) -> dict:
    """The save's entities as a drill-down tree under a root named after the save, marked for the component filter.

    Reads the save's current state (`save_sources`) with story-simulator's
    component schemas (`builtins`, default ``manifest/builtins.yaml`` next to
    the save's ``data/`` directory). Nested YAML keys (``parent`` rows) nest
    below their parent. `hide` names component rows to leave out, such as
    what a player mustn't read: a component type, or ``type.field=value``
    for only its rows with that value.

    Components
    ----------
    - how: How are a save's entities and every component on each laid out for browsing?
    - how_parent: registry_view
    """
    from emc2p.registrar import Registrar  # the heavy pipeline, only when a tree is built

    save = Path(save_dir)
    files = save_sources(save)
    builtins = Path(builtins) if builtins else save.resolve().parent.parent / "manifest" / "builtins.yaml"
    registry = Registrar.from_manifest(([str(builtins)] if builtins.exists() else []) + [str(f) for f in files]).registry
    tree = registry_to_tree(registry, root=top_level_keys(files), child_noun="node")
    tree = add_images(registry, add_source_urls(registry, tree))
    nodes, root = tree["nodes"], tree["root"]
    for spec in hide:
        component, _, test = spec.partition(".")
        field, _, value = test.partition("=")
        for comps in (n.get("components") or {} for n in nodes.values()):
            kept = [r for r in comps.pop(component, []) if test and str(r.get(field)) != value]
            if kept:
                comps[component] = kept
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
    tree["rules"] = [{"type": "*", "filter": "only"}]
    return tree
