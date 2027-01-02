"""The how graph as a drill-down tree: where each entity hangs, and what its node shows.

Components
----------
- how: How does a project's reasoning become data to browse from the mission down?
- how_parent: emc2p_how_tree_views
"""

from __future__ import annotations

import os
from pathlib import Path

from ..utils import undocumented_ids
from .common import _clean
from .drilldown_trees import _attach_components, _root_ids
from .tree_page import render_tree_html

# Tests in a file or directory named like this are human-validated (extra carefully
# verified, e.g. tests/test_human_validated/ or test_acceptance.py) and shown apart.
VALIDATED_TEST_PREFIXES = ("test_human_validated", "test_acceptance")


def _is_validated_location(loc: str | None) -> bool:
    """True if any path segment of `loc` (``path::name``) starts with a VALIDATED_TEST_PREFIXES entry.

    Components
    ----------
    - how_parent: emc2p_how_node_details
    """
    if not loc:
        return False
    path = loc.split("::", 1)[0].split(":", 1)[-1]
    return any(Path(part).stem.startswith(VALIDATED_TEST_PREFIXES) for part in Path(path).parts)


def _py_module(key: str, filepath: str) -> str:
    """The module part of a Python entity's dotted `key`, matched against its `filepath`.

    Components
    ----------
    - how_parent: emc2p_how_node_details
    """
    bare = key.lstrip("/.")  # keys of absolute paths can start with "/."
    off = len(key) - len(bare)
    dotted = filepath[:-3].replace("/", ".").lstrip(".")
    if bare == dotted or bare.startswith(dotted + "."):
        return key[:off + len(dotted)]
    parts = bare.split(".")
    for i in range(len(parts), 0, -1):
        if dotted.endswith(".".join(parts[:i])):
            return key[:off + len(".".join(parts[:i]))]
    return key


def _how_kind(key: str, filepath: str, comps: dict) -> str:
    """Rough object kind for display: concept, file, definition, module, class, function, variable.

    Components
    ----------
    - how_parent: emc2p_how_node_details
    """
    if "source_file" in comps:
        loc = comps["source_file"][0].get("value") or ""
        if _clean(comps["source_file"][0].get("kind")):
            return comps["source_file"][0]["kind"]
        if "::" not in loc:
            return "file"
        return "variable" if loc.split("::", 1)[0].endswith(".py") else "definition"
    if not filepath.endswith(".py"):
        return "concept"
    if key == _py_module(key, filepath):
        return "module"
    return "class" if key.rsplit(".", 1)[-1][:1].isupper() else "function"


def _definitions(registry, info: dict) -> set:
    """The entities of `info` that define a component type: written in a data file, with a ``component_type`` or ``field`` component.

    Components
    ----------
    - how_parent: emc2p_how_node_details
    """
    out = set()
    for t in ("component_type", "field"):
        if t in registry.component_types:
            out |= {i for i in registry.get(t).to_pandas()["entity_id"] if i in info and info[i]["file"] and not info[i]["file"].endswith(".py")}
    return out


def _place_definitions(definitions: set, info: dict, comps: dict, parent_of: dict) -> None:
    """Give each of `definitions` with no parent one in `parent_of`: the nearest placed entity it is nested in, else its file's stand-in.

    A file's stand-in is the entity naming that file, or a folder holding
    it, with ``source_file``: the closest match, preferring the
    definition's own project.

    Components
    ----------
    - how_parent: emc2p_how_node_details
    """
    from ..dataflows.etl.load_manifest import _BUILTINS_DIRS

    dirs = {tag: Path(d).resolve() for tag, d in _BUILTINS_DIRS}
    by_key = {(d["file"], d["key"]): i for i, d in info.items()}
    stand_ins = _stand_ins(info, comps, parent_of)
    for i in sorted(definitions - set(parent_of), key=lambda i: (info[i]["key"].count("."), info[i]["path"])):
        file, parts = info[i]["file"], info[i]["key"].split(".")
        above = [by_key.get((file, ".".join(parts[:n]))) for n in range(len(parts) - 1, 0, -1)]
        holder = next((p for p in above if p in parent_of), None)
        if holder is None:
            tag, _, stem = file.partition(".")
            path = str(dirs[tag] / f"{stem}.yaml") if tag in dirs else os.path.abspath(file)
            holder = _nearest_stand_in(path, stand_ins, info)
        if holder is not None:
            parent_of[i] = [(holder, None)]


def _stand_ins(info: dict, comps: dict, parent_of: dict) -> list[tuple[str, str]]:
    """``(path, entity)`` for each placed entity that names a whole file or folder with ``source_file``.

    Components
    ----------
    - how_parent: how_tree._place_definitions
    """
    return [(loc.strip("/"), i) for i, c in comps.items() if i in info and i in parent_of
            for r in c.get("source_file", []) if (loc := _clean(r.get("value"))) and "::" not in loc]


def _nearest_stand_in(path: str, stand_ins: list[tuple[str, str]], info: dict) -> str | None:
    """The one of `stand_ins` whose file or folder holds the absolute `path` most closely, preferring one of `path`'s own project.

    Components
    ----------
    - how_parent: how_tree._place_definitions
    """
    near = [(len(loc), len(os.path.commonprefix([path, os.path.abspath(info[s]["file"])])), s)
            for loc, s in stand_ins if f"/{loc}/" in f"{path}/"]
    return max(near)[2] if near else None


def _place_modules(undocumented: set, info: dict, comps: dict, parent_of: dict) -> None:
    """Give each Python module with no parent one in `parent_of` where there is one, so what it contains isn't cut off.

    That is the stand-in for its file or for the nearest folder holding it.
    A module of `undocumented` takes the package module (``__init__.py``)
    of a folder above it when that is nearer. A documented one doesn't: a
    file whose author forgot its ``how_parent`` should still show up as
    having no place (`how_coverage`).

    Components
    ----------
    - how: How does code in a file that names no parent still reach the mission?
    - how_parent: how_tree.registry_to_how_tree
    """
    stand_ins = _stand_ins(info, comps, parent_of)
    modules = {os.path.abspath(d["file"]): i for i, d in info.items()
               if d["file"].endswith(".py") and d["key"] == _py_module(d["key"], d["file"])}
    for i in sorted(set(modules.values()) - set(parent_of), key=lambda i: info[i]["path"]):
        path = Path(os.path.abspath(info[i]["file"]))
        for spot in (path, *path.parents):
            package = modules.get(str(spot / "__init__.py")) if i in undocumented else None
            here = [(loc, s) for loc, s in stand_ins if f"{spot}".endswith(f"/{loc}")]
            holder = _nearest_stand_in(str(spot), here, info) or (package if package != i else None)
            if holder is not None:
                parent_of[i] = [(holder, None)]
                break


def registry_to_how_tree(registry, root: str | None = None) -> dict:
    """Convert `registry`'s how graph to `{"root": id, "nodes": {id: {...}}}`.

    Each entity names its parent with a ``how_parent`` component and its
    own need with a ``how`` question (shown on its card); an entity may
    have several parents (e.g. one project adopting another's entity via
    ``same_as``), making the graph a DAG. A Python entity (class,
    function) with no ``how_parent`` falls back to the module or class
    that contains it, as does a stand-in for a Python variable (one whose
    ``source_file`` is ``path.py::Name``). The definition of a component
    type falls back to what it is nested in, or its file's stand-in, and
    names its type under ``defines``. Code nobody has documented is in the
    tree by the same rules, with an ``undocumented`` component to tell it
    apart. A module falls back to what stands for its file or folder
    (`_place_modules`). Children keep registry row order. ``test``
    components (``source`` = a test, ``value`` = what it tests) and
    ``tests`` components (owned by the test, ``value`` = what it tests;
    hand-written) become each node's ``tests`` list; the hand-written ones
    are also listed in ``hand_tests``. `root` is an entity key (e.g.
    ``emc2p_mission``) or a list of them; by default, every entity
    with children but no parent. Several roots hang under one virtual
    root node, ``__how_root__``. Each node's ``path`` is its full entity path
    (``entity_id.path``), which the viewer's copy button copies.

    Components
    ----------
    - how: How does the how graph become a drill-down tree?
    - how_parent: entity_graph.how_tree
    """
    ids = registry.get("entity_id").to_pandas()
    info = {}
    for r in ids.itertuples():
        key = str(r.path).split(":", 1)[1] if ":" in str(r.path) else str(r.path)
        info[r.value] = dict(key=key, file=_clean(r.filepath) or "", path=_clean(r.path))
    comps: dict = {}
    for t in ("description", "source_file", "how"):
        if t in registry.component_types:
            for row in registry.get(t).to_pandas().to_dict("records"):
                comps.setdefault(row["entity_id"], {}).setdefault(t, []).append(row)
    parent_of: dict = {}  # child -> [(parent, note), ...]
    if "how_parent" in registry.component_types:
        for row in registry.get("how_parent").to_pandas().to_dict("records"):
            if row["entity_id"] in info and row.get("value_eid") in info:
                parent_of.setdefault(row["entity_id"], []).append((row["value_eid"], _clean(row.get("note"))))
    # Code containment as the default parent of a Python class/function.
    by_key = {(d["file"], d["key"]): i for i, d in info.items() if d["file"].endswith(".py")}
    for i, d in info.items():
        if i in parent_of or not d["file"].endswith(".py"):
            continue
        parts = d["key"].split(".")
        for n in range(len(parts) - 1, 0, -1):
            p = by_key.get((d["file"], ".".join(parts[:n])))
            if p is not None:
                parent_of[i] = [(p, None)]
                break
    # ...and of a stand-in for a Python variable (``source_file: f.py::Name``):
    # the module or class holding it, preferring the stand-in's own project.
    for i, c in comps.items():
        loc = _clean(c.get("source_file", [{}])[0].get("value")) or ""
        if i in parent_of or i not in info or "::" not in loc:
            continue
        path, qual = loc.split("::", 1)
        if not path.endswith(".py"):
            continue
        holder = qual.rsplit(".", 1)[0] if "." in qual else ""
        cands = [j for (f, k), j in by_key.items()
                 if (f == path or f.endswith("/" + path))
                 and k == _py_module(k, f) + (f".{holder}" if holder else "")]
        if cands:
            own = info[i]["file"]
            best = max(cands, key=lambda j: len(os.path.commonprefix([own, info[j]["file"]])))
            parent_of[i] = [(best, None)]
    definitions = _definitions(registry, info)
    _place_definitions(definitions, info, comps, parent_of)
    _place_modules(undocumented_ids(registry), info, comps, parent_of)
    # Validation links: inferred ``test`` rows (source = test) and hand-written
    # ``tests`` components owned by the test itself (e.g. from its docstring).
    tests_of: dict = {}
    hand_of: dict = {}
    for t, src, hand in (("test", "source_eid", False), ("tests", "entity_id", True)):
        if t in registry.component_types:
            for row in registry.get(t).to_pandas().to_dict("records"):
                if row.get(src) in info and row.get("value_eid") in info:
                    tests_of.setdefault(row["value_eid"], []).append(row[src])
                    if hand:
                        hand_of.setdefault(row["value_eid"], []).append(row[src])
    children: dict = {}
    for c, ps in parent_of.items():
        for p, _ in ps:
            if c not in children.setdefault(p, []):
                children[p].append(c)
    if root is None:
        roots = [p for p in children if p not in parent_of]
    else:
        roots = _root_ids(info, root)
    nodes: dict = {}
    if len(roots) == 1:
        root_id = roots[0]
    else:
        root_id = "__how_root__"
        nodes[root_id] = dict(name="how graph", kind="concept", description="Every root of the how graph.",
                              question=None, note=None, location=None, children=roots, tests=[],
                              hand_tests=[], validated=False)
    stack = list(reversed(roots))
    while stack:
        n = stack.pop()
        if n in nodes:
            continue
        d, c = info[n], comps.get(n, {})
        kind = _how_kind(d["key"], d["file"], c)
        if "source_file" in c:
            loc = c["source_file"][0].get("value")
        elif d["file"].endswith(".py"):
            module = _py_module(d["key"], d["file"])
            qual = d["key"][len(module) + 1:]
            loc = d["file"] + (f"::{qual}" if qual else "")
        else:
            loc = None
        desc = c.get("description", [{}])[-1].get("value") or ""
        q = _clean(c.get("how", [{}])[-1].get("value"))
        nodes[n] = dict(name=d["key"].rsplit(".", 1)[-1] if d["file"].endswith(".py") else d["key"],
                        kind=kind, description=_clean(desc), question=q, note=(parent_of.get(n) or [(None, None)])[0][1],
                        location=loc, path=d["path"], children=children.get(n, []), tests=tests_of.get(n, []),
                        hand_tests=hand_of.get(n, []), validated=_is_validated_location(loc))
        if n in definitions:
            nodes[n]["defines"] = d["key"].rsplit(".", 1)[-1]
        stack.extend(reversed(children.get(n, [])))
    _attach_components(registry, nodes, in_fields=_HOW_TREE_FIELDS)
    return dict(root=root_id, nodes=nodes, child_noun="how")


# Component types a how tree node also holds as fields of its own (question, location, tests...).
_HOW_TREE_FIELDS = {"description", "how", "how_parent", "source_file", "test", "tests"}


def render_how_tree_html(tree: dict, title: str = "How Chain") -> str:
    """Embed `tree` into the drill-down viewer, returning standalone HTML.

    Components
    ----------
    - how: How is the how graph viewed?
    - how_parent: entity_graph.how_tree
    """
    return render_tree_html(tree, title)
