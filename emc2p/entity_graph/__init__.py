"""Entity-graph export: a registry's entities, components and `*_eid` links
as nodes/edges, plus a self-contained mobile HTML viewer for them.

Works on any live registry (e.g. an MCP session's open Registrar), so the
view matches the running state without re-ingesting a manifest.

Components
----------
- how: How do people browse what a registry holds?
- how_parent: emc2p_viewer_foundations
"""

from __future__ import annotations

import base64
import hashlib
import json
import math
import os
import re
from collections import Counter
from pathlib import Path
from typing import Any

from ..utils import undocumented_ids
from .component_styles import styled_tree

TEMPLATE_PATH = Path(__file__).parent / "template.html"
DATA_PLACEHOLDER = "/*__DATA__*/null"
_SKIPPED_TYPES = ("entity_id", "invalid_field")


def _clean(v: Any) -> Any:
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return None
    if hasattr(v, "item"):
        v = v.item()
    return v.isoformat() if hasattr(v, "isoformat") else v


def registry_to_graph(registry) -> dict:
    """Convert `registry` to `{"nodes": [...], "edges": [...]}`.

    One node per entity (with every component it carries); one edge per
    `*_eid` field pointing at a known entity, typed by its component type.

    Components
    ----------
    - how: How does a registry become nodes and edges?
    - how_parent: emc2p_entity_graph_view
    """
    nodes = {
        r.value: dict(id=r.value, name=r.display_key, alias=_clean(r.display_alias),
                      path=r.path, file=_clean(r.filepath), components=[])
        for r in registry.get("entity_id").to_pandas().itertuples()
    }
    edges = []
    for t in registry.component_types:
        if t in _SKIPPED_TYPES:
            continue
        for row in registry.get(t).to_pandas().to_dict("records"):
            eid = row.pop("entity_id")
            f = {k: _clean(v) for k, v in row.items()
                 if not k.startswith("_") and k != "component_index" and _clean(v) is not None}
            if not f.get("modifier"):
                f.pop("modifier", None)
            for k, v in f.items():
                if k.endswith("_eid") and v in nodes:
                    edges.append(dict(source=eid, target=v, type=t))
            if eid in nodes:
                nodes[eid]["components"].append(dict(type=t, fields=f))
    return dict(nodes=list(nodes.values()), edges=edges)


def render_graph_html(graph: dict) -> str:
    """Embed `graph` into the viewer template, returning standalone HTML.

    Components
    ----------
    - how: How is the entity graph viewed?
    - how_parent: emc2p_entity_graph_view
    """
    data = json.dumps(graph, default=str).replace("</", "<\\/")
    return TEMPLATE_PATH.read_text().replace(DATA_PLACEHOLDER, data)


def write_graph(registry, output_path: str | Path) -> Path:
    """Write `registry`'s graph to `output_path`: JSON if it ends in
    `.json`, otherwise the HTML viewer.

    Components
    ----------
    - how: How is the entity graph saved?
    - how_parent: emc2p_entity_graph_view
    """
    path = Path(output_path)
    graph = registry_to_graph(registry)
    text = json.dumps(graph, default=str) if path.suffix == ".json" else render_graph_html(graph)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


HOW_TREE_TEMPLATE_PATH = Path(__file__).parent / "how_tree.html"
DATA_VIEWER_PATH = Path(__file__).parent / "data_viewer.js"
DATA_VIEWER_PLACEHOLDER = "/*__DATA_VIEWER__*/"


def data_viewer_js() -> str:
    """The registry data viewer's script (data_viewer.js: logic and markup, no style), safe to inline in a ``<script>``.

    how_tree.html builds on it, and other projects' pages
    inline it to show a registry the same way under their own style.

    Components
    ----------
    - how: How does another page get the same registry data viewer as the topics page?
    - how_parent: render_tree_html
    """
    return DATA_VIEWER_PATH.read_text().replace("</script", "<\\/script")

MATH_DIR = Path(__file__).parent / "math"
MATH_PLACEHOLDER = "<!--__MATH__-->"
# The same rule as data_viewer.js's richText: $$display$$, or $inline$ paired in one paragraph,
# opened before a non-space and closed after one, not followed by a digit.
_MATH_RE = re.compile(r"\$\$(?:(?!\n[ \t]*\n)[^$])+?\$\$"
                      r"|(?<![\\$])\$(?![\s${]|[A-Z_][A-Z0-9_]+\b)(?:[^$\n]|\n(?![ \t]*\n))*?[^\s$\\]\$(?![\d$])")


def has_math(value) -> bool:
    """Whether any text in `value` (a string, or a dict/list holding strings) holds math richText would typeset.

    Components
    ----------
    - how: How does a page decide whether to inline the math engine and font?
    - how_parent: math_assets_html
    """
    if isinstance(value, str):
        return bool(_MATH_RE.search(value))
    if isinstance(value, dict):
        return any(has_math(v) for v in value.values())
    if isinstance(value, (list, tuple)):
        return any(has_math(v) for v in value)
    return False


def math_assets_html() -> str:
    """Temml (TeX to MathML) and a STIX Two Math subset, as a ``<style>`` and a ``<script>`` with nothing fetched.

    data_viewer.js's richText uses ``temml`` when the page holds it; the
    font is embedded as a data URI so the page typesets math offline, in a
    sandboxed frame. About 380 KB, so pages add it only when their data has
    math (`has_math`). Sources and licenses: emc2p/entity_graph/math/README.md.

    Components
    ----------
    - how: How does a page show math as typeset math, offline?
    - how_parent: render_tree_html
    - source_file: emc2p/entity_graph/math
    """
    font = base64.b64encode((MATH_DIR / "STIXTwoMath-subset.woff2").read_bytes()).decode()
    css = (MATH_DIR / "temml-stix2.css").read_text().replace("/*__MATH_FONT__*/", f"data:font/woff2;base64,{font}")
    js = (MATH_DIR / "temml.min.js").read_text().replace("</script", "<\\/script")
    return f"<style>{css}</style>\n<script>{js}</script>"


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
    - how_parent: __init__._place_definitions
    """
    return [(loc.strip("/"), i) for i, c in comps.items() if i in info and i in parent_of
            for r in c.get("source_file", []) if (loc := _clean(r.get("value"))) and "::" not in loc]


def _nearest_stand_in(path: str, stand_ins: list[tuple[str, str]], info: dict) -> str | None:
    """The one of `stand_ins` whose file or folder holds the absolute `path` most closely, preferring one of `path`'s own project.

    Components
    ----------
    - how_parent: __init__._place_definitions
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
    - how_parent: __init__.registry_to_how_tree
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


def _root_ids(info: dict, root) -> list:
    """Ids of the root keys in `root` (one key or a list), skipping keys no entity has.

    A key can be missing on purpose, e.g. when building an older version
    that predates one project's root; raises if none is found.

    Components
    ----------
    - how_parent: __init__.registry_to_tree
    """
    keys = [root] if isinstance(root, str) else list(root)
    by_key = {d["key"]: i for i, d in info.items()}
    found = [by_key[k] for k in keys if k in by_key]
    if not found:
        raise ValueError(f"none of the root keys {keys} is an entity")
    return found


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
    - how_parent: emc2p_how_tree_views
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
_TREE_HIDDEN_TYPES = {"entity_id", "invalid_field", "parent"}
_TREE_HIDDEN_FIELDS = {"entity_id", "component_index", "modifier", "is_primary", "is_inherited"}


def _attach_components(registry, nodes: dict, in_fields=()) -> None:
    """Give each node of a tree its ``components`` and its ``open_questions`` count.

    ``components`` maps a component type to its rows, each a dict of its
    non-null fields; internal columns, resolved ``*_eid`` ids and the
    ``parent`` rows (the tree shows them) are left out. A row may also hold
    two values about itself, which no page lists as fields: ``_index``, its
    ``component_index`` when that identifies it (`_own_indexes`), and
    ``_in_fields`` when it is one of the `in_fields` types, whose content
    the node also holds elsewhere, so a diff doesn't count it twice.
    ``open_questions`` counts ``question`` rows whose ``status`` is ``open``.

    Components
    ----------
    - how_parent: __init__.registry_to_tree
    """
    for n in nodes.values():
        n.setdefault("components", {})
        n.setdefault("open_questions", 0)
    tables = {}
    for t in registry.component_types:
        df = registry.get(t).to_pandas()
        if t not in ("entity_id", "invalid_field") and not df.empty and "entity_id" in df:
            tables[t] = df[df["entity_id"].isin(nodes.keys())].to_dict("records")
    own_index = _own_indexes(registry, tables)
    for t, rows in tables.items():
        if t in _TREE_HIDDEN_TYPES:
            continue
        for row in rows:
            fields = {k: _clean(v) for k, v in row.items()
                      if k not in _TREE_HIDDEN_FIELDS and not k.startswith("_") and not k.endswith("_eid")
                      and _clean(v) is not None}
            node = nodes[row["entity_id"]]
            if t == "question" and fields.get("status", "open") == "open":
                node["open_questions"] += 1
            index = own_index(row)
            if index is not None:
                fields["_index"] = index
            if t in in_fields:
                fields["_in_fields"] = True
            node["components"].setdefault(t, []).append(fields)


def _own_indexes(registry, tables: dict):
    """A function giving a component row's ``component_index``, or None when that doesn't identify it.

    ``component_index`` is the component's 0-based position in its entity's
    own list, counting every type (tags and ``parent`` rows too). It says
    nothing certain about a row that was inherited, that came from a
    docstring (there is no list to count in), or whose entity took in
    another's rows through ``same_as``; nor when two rows share it. One
    entry that declares several rows (a list, or a ``field`` of several
    names) numbers them on from its own position, so where it ends the list
    its later rows are numbered past the end. `tables` maps each component
    type to its rows.

    Components
    ----------
    - how: How is a component numbered so that a reader can find the entry in a file?
    - how_parent: _attach_components
    """
    ids = registry.get("entity_id").to_pandas()
    unlisted = {r.value for r in ids.itertuples() if str(_clean(r.filepath) or "").endswith(".py")}
    unlisted |= {r["entity_id"] for r in tables.get("same_as", [])}

    def index(row):
        i = _clean(row.get("component_index"))
        if i is None or i < 0 or _clean(row.get("is_inherited")) or row["entity_id"] in unlisted:
            return None
        return int(i)

    seen = Counter((r["entity_id"], index(r)) for rows in tables.values() for r in rows)
    return lambda row: index(row) if seen[row["entity_id"], index(row)] == 1 else None


def _relation_parents(registry, relation: str) -> dict:
    """``{child: [(parent, note), ...]}`` from `relation`'s rows (its ``value_eid``, else its one ``*_eid`` column).

    Components
    ----------
    - how_parent: emc2p_drilldown_trees
    """
    if relation not in registry.component_types:
        return {}
    df = registry.get(relation).to_pandas()
    target = "value_eid" if "value_eid" in df else next((c for c in df.columns if c.endswith("_eid")), None)
    out: dict = {}
    for row in df.to_dict("records") if target else []:
        if isinstance(row.get(target), str):
            out.setdefault(row["entity_id"], []).append((row[target], _clean(row.get("note"))))
    return out


def registry_to_tree(registry, relation: str = "parent", root=None, subtitle: str | None = None,
                     child_noun: str = "child") -> dict:
    """Convert any hierarchy in `registry` to the drill-down tree `render_tree_html` shows.

    Each entity is a node and each `relation` row (e.g. ``parent``, which
    nested YAML keys produce, or ``how_parent``) links it under its target;
    an entity may have several parents. Every node carries its components
    (see `_attach_components`), so selecting it shows them all, and an
    ``open_questions`` count, and its full entity
    ``path`` (which the viewer's copy button copies). `subtitle` names a
    component type whose latest row's first text field (``value``, else
    the first str) is shown under each node's name. `root` is an entity
    key, a list of them, or None for every parentless entity outside the
    builtins that has children or a `subtitle` row (so flat topics are
    roots too). `child_noun` labels the list of
    children (``"3 subtopics"``).

    Components
    ----------
    - how: How can any hierarchy of entities be browsed one level at a time, with every fact on each?
    - how_parent: emc2p_drilldown_trees
    """
    ids = registry.get("entity_id").to_pandas()
    info = {}
    for r in ids.itertuples():
        key = str(r.path).split(":", 1)[1] if ":" in str(r.path) else str(r.path)
        info[r.value] = dict(key=key, file=_clean(r.filepath) or "", path=_clean(r.path))
    parent_of = {c: [(p, note) for p, note in ps if p in info] for c, ps in _relation_parents(registry, relation).items()
                 if c in info}
    children: dict = {}
    for c, ps in parent_of.items():
        for p, _ in ps:
            if c not in children.setdefault(p, []):
                children[p].append(c)
    if root is None:
        with_rows = set()
        if subtitle and subtitle in registry.component_types:
            df = registry.get(subtitle).to_pandas()
            with_rows = set(df["entity_id"]) if "entity_id" in df else set()
        roots = [p for p in info if (p in children or p in with_rows) and not parent_of.get(p)
                 and not info[p]["file"].startswith("builtins.")]
    else:
        roots = _root_ids(info, root)
    nodes: dict = {}
    if len(roots) == 1:
        root_id = roots[0]
    else:
        root_id = "__tree_root__"
        nodes[root_id] = dict(name="all", kind=None, description=None, question=None, note=None, location=None,
                              children=roots, tests=[], hand_tests=[], validated=False)
    stack = list(reversed(roots))
    while stack:
        n = stack.pop()
        if n in nodes:
            continue
        d = info[n]
        nodes[n] = dict(name=d["key"].rsplit(".", 1)[-1], kind=None, description=None, question=None,
                        note=(parent_of.get(n) or [(None, None)])[0][1], location=d["file"] or None, path=d["path"],
                        children=children.get(n, []), tests=[], hand_tests=[], validated=False)
        stack.extend(reversed(children.get(n, [])))
    _attach_components(registry, nodes)
    for n in nodes.values():
        comps = n["components"]
        _mark_current_state(n)
        desc = comps.get("description")
        if desc:
            n["description"] = desc[-1].get("value")
            desc[-1]["_in_fields"] = True
        rows = comps.get(subtitle) if subtitle else None
        if rows:
            last = rows[-1]
            n["question"] = last.get("value") or next((v for v in last.values() if isinstance(v, str)), None)
    return dict(root=root_id, nodes=nodes, child_noun=child_noun)


STATE_TYPES = ("work_state",)


def _mark_current_state(node: dict) -> None:
    """Set `node`'s ``state`` to its latest `STATE_TYPES` row's ``value``, marking older rows ``_past``.

    These types are time_dimension'd on ``time``: the row with the highest
    ``time`` (rows without one count as earliest, in written order) is the
    current state, and the rest are history, which the page still lists
    but doesn't colour the entity by. Rows are sorted oldest first.

    Components
    ----------
    - how: How does a topic's card show whether the topic awaits review?
    - how_parent: __init__.registry_to_tree
    """
    for t in STATE_TYPES:
        rows = node["components"].get(t)
        if not rows:
            continue
        rows.sort(key=lambda r: (r.get("time") is not None, str(r.get("time") or "")))
        for r in rows[:-1]:
            r["_past"] = True
        node["state"] = rows[-1].get("value")


_HOW_STOPWORDS = {"a", "an", "the", "of", "to", "and", "or", "for", "in", "on", "by", "is", "it", "py"}


_IRREGULAR = {"found": "find", "made": "make", "built": "build", "ran": "run", "written": "write",
              "wrote": "write", "chosen": "choose", "chose": "choose", "kept": "keep", "held": "hold",
              "got": "get", "gotten": "get", "saw": "see", "seen": "see", "sent": "send", "told": "tell"}


def _stem(word: str) -> str:
    """Base form for irregular verbs (``found`` -> ``find``); other words pass through.

    Components
    ----------
    - how_parent: emc2p_how_neighbour_rules
    """
    return _IRREGULAR.get(word, word)


def _same_word(a: str, b: str) -> bool:
    """Whether two stems are one word: equal, or sharing a prefix of 5 letters (or all of a shorter one).

    Components
    ----------
    - how_parent: emc2p_how_neighbour_rules
    """
    if a == b:
        return True
    shorter = min(len(a), len(b))
    if shorter < 3:
        return False
    return len(os.path.commonprefix([a, b])) >= min(5, shorter)


def _words(text: str) -> list[str]:
    """Lower-case words of `text`, splitting snake_case, camelCase, dots and dashes.

    Components
    ----------
    - how_parent: emc2p_how_neighbour_rules
    """
    text = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", text)
    return [w for w in re.split(r"[^a-z0-9]+", text.lower()) if w]


def _name_stems(node: dict, prefixes: tuple[str, ...]) -> set[str]:
    """Significant stems of a how-tree node's own name, project prefix removed.

    Components
    ----------
    - how_parent: emc2p_how_neighbour_rules
    """
    name = node["name"]
    if name == "__init__" and node.get("location"):
        name = Path(node["location"].split("::")[0]).parent.name
    name = name.rsplit(".", 1)[-1].rsplit("__", 1)[-1]
    if name + "_" in prefixes:  # a package named after its own project
        return set()
    for p in prefixes:
        if name.startswith(p) and len(name) > len(p):
            name = name[len(p):]
            break
    return {_stem(w) for w in _words(name) if w not in _HOW_STOPWORDS}


def is_undocumented(node: dict) -> bool:
    """Whether a tree's `node` is code in the graph only because the code has it (its ``undocumented`` component).

    Components
    ----------
    - how: How is code that nobody has written about told apart from the rest?
    - how_parent: __init__.audit_how_tree
    """
    return "undocumented" in (node.get("components") or {})


def audit_how_tree(tree: dict, max_children: int | None = None) -> list[dict]:
    """Check `tree` (from `registry_to_how_tree`) against the rules relating a node to its neighbours.

    ``self_reference`` / ``child_reference``: a question never names its own
    entity or one of its children (every significant word of the name
    appearing, as the same word or one sharing its first five letters, e.g.
    ``save``/``saved``) -- the need comes from outside, so naming the answer
    would loop back on itself. The per-question rules (form, no pronouns)
    are field validators on ``how`` instead, and ``option_how`` (no how on
    an option among candidates) needs the registry; `audit_how` reports all.

    ``max_children``: no node has more than `max_children` children; a node
    with more should be broken up into further subtrees. Checked on every
    node, asked or not, when a limit is given (`audit_how` passes the
    registry's own); skipped when `max_children` is None.

    Neither rule looks at a child tagged ``undocumented``, nor at a module
    that names no ``how_parent`` and so hangs from its folder's stand-in:
    nobody chose its name as an answer or its place among the others.

    Names are compared without their project prefix, taken from each root
    (``acme_mission`` -> ``acme_``). Returns one dict per violation:
    ``id``, ``name``, ``question``, ``rule`` and ``detail``.

    Components
    ----------
    - how_parent: emc2p_how_neighbour_rules
    """
    nodes = tree["nodes"]
    roots = nodes[tree["root"]]["children"] if tree["root"] == "__how_root__" else [tree["root"]]
    prefixes = tuple(sorted({nodes[r]["name"].rsplit("_", 1)[0] + "_" for r in roots if "_" in nodes[r]["name"]},
                            key=len, reverse=True))
    out = []
    for i, n in nodes.items():
        children = [c for c in n["children"] if not is_undocumented(nodes[c]) and not (
            nodes[c].get("kind") == "module" and "how_parent" not in nodes[c].get("components", {"how_parent": []}))]
        if max_children is not None and i != tree["root"] and len(children) > max_children:
            out.append(dict(id=i, name=n["name"], question=n.get("question"), rule="max_children",
                            detail=f"{len(children)} children > {max_children}"))
        q = n.get("question")
        if not q:
            continue
        said = {_stem(w) for w in _words(q)[1:]}  # past the leading "How"

        def named(stems):
            return bool(stems) and all(any(_same_word(t, w) for w in said) for t in stems)

        if named(_name_stems(n, prefixes)):
            out.append(dict(id=i, name=n["name"], question=q, rule="self_reference", detail=n["name"]))
        for c in children:
            if named(_name_stems(nodes[c], prefixes)):
                out.append(dict(id=i, name=n["name"], question=q, rule="child_reference", detail=nodes[c]["name"]))
    return out


def _option_hows(registry, nodes: dict) -> list[dict]:
    """``option_how`` violations: a how question on an option among candidates.

    An option is the source of a relation whose type carries a ``selected``
    field (``solution`` and ``requirement`` among the builtins), found from
    the registry's own tables rather than a fixed list, and only when it is
    one of several candidates: its row has ``selected`` set (true or false),
    or another entity holds the same relation to the same target. A sole
    implementation with no selection recorded is not an option. Candidates are
    different answers to their target's one need, so an option asks no how
    of its own unless it also has an ``asks_own_how`` component set
    true, for an option that opens a need of its own. ``detail`` names the
    relation type.

    Components
    ----------
    - how_parent: __init__.audit_how
    """
    if "how" not in registry.component_types:
        return []
    asked = {r["entity_id"]: _clean(r.get("value")) for r in registry.get("how").to_pandas().to_dict("records")
             if _clean(r.get("value"))}
    allowed = set()
    if "asks_own_how" in registry.component_types:
        flags = registry.get("asks_own_how").to_pandas()
        allowed = set(flags[flags["value"].fillna(True).astype(bool)]["entity_id"])
    out, seen = [], set()
    for t in sorted(registry.component_types):
        if t in ("how", "asks_own_how"):
            continue
        df = registry.get(t).to_pandas()
        if "selected" not in df.columns or "entity_id" not in df.columns:
            continue
        if "value" in df.columns:
            rivals = df.groupby("value")["entity_id"].nunique()
            chosen = df["selected"].notna() | df["value"].map(rivals).gt(1)
            df = df[chosen]
        else:
            df = df[df["selected"].notna()]
        for i in df["entity_id"].unique():
            if i in asked and i not in allowed and i not in seen:
                seen.add(i)
                n = nodes.get(i, {})
                out.append(dict(id=i, name=n.get("name", i), question=asked[i], rule="option_how", detail=t))
    return out


_HOW_FIELD_RULES = {"pattern": ("how_form", 'must start with "How" and end with its only "?"'),
                    "forbidden_pattern": ("pronoun", "must name things, not use pronouns")}


def audit_how(registry, root=None) -> tuple[dict, list[dict]]:
    """Check `registry`'s how graph against every how rule; return ``(tree, violations)``.

    The per-question rules are the ``how`` component's own field validators
    (``pattern``, ``forbidden_pattern``), already run when the registry was
    loaded and recorded as ``invalid_field`` rows; the rules relating a
    question to its neighbours come from `audit_how_tree`. ``option_how``:
    an option among candidates (the source of a relation whose type carries
    a ``selected`` field, e.g. ``solution``) asks no how of its own, unless
    it has an ``asks_own_how`` component (see `_option_hows`). `root` is as for
    `registry_to_how_tree`. Violations are dicts as `audit_how_tree` returns.
    The sibling limit is the registry's ``max_children`` config row on the
    ``how`` component type: a project's own row when there is one, else the
    builtin default (``is_default``).

    Components
    ----------
    - how: How are the how rules checked across a whole graph?
    - how_parent: emc2p_how_checks
    """
    tree = registry_to_how_tree(registry, root=root)
    nodes = tree["nodes"]
    out = []
    if "invalid_field" in registry.component_types:
        bad = registry.get("invalid_field").to_pandas()
        for row in bad[bad["component_type"] == "how"].to_dict("records"):
            rule, detail = _HOW_FIELD_RULES.get(row.get("error_type"), (row.get("error_type"), ""))
            n = nodes.get(row["entity_id"], {})
            out.append(dict(id=row["entity_id"], name=n.get("name", row["entity_id"]),
                            question=row.get("value"), rule=rule, detail=detail))
    out += _option_hows(registry, nodes)
    cfg = registry.get("config").to_pandas()
    cfg = cfg[(cfg["entity_id"] == registry.get_entity_id("how")) & (cfg["key"] == "max_children")]
    max_children = int(cfg.sort_values("is_default", kind="stable")["value"].iloc[0])  # own row before default
    return tree, out + audit_how_tree(tree, max_children=max_children)


def _repo_root(path: str) -> str | None:
    """The nearest directory at or above `path` holding a ``.git`` entry.

    Components
    ----------
    - how_parent: emc2p_how_checks
    """
    d = os.path.dirname(os.path.abspath(path))
    while d != os.path.dirname(d):
        if os.path.exists(os.path.join(d, ".git")):
            return d
        d = os.path.dirname(d)
    return None


def how_coverage(registry, tree: dict, repo_roots) -> list[dict]:
    """List the git-tracked text files under `repo_roots` that `tree` doesn't represent.

    A file is represented, all its lines with it, when a node of `tree` is a
    Python entity defined in it, is defined in it (e.g. a how-graph YAML
    file), or names it or a folder holding it with ``source_file`` (a path
    relative to the repo holding the node's own definition). Empty and
    binary files need no node. Returns ``{"file", "lines"}`` dicts, by path.

    Components
    ----------
    - how: How is every line of a project checked for a place in the how graph?
    - how_parent: emc2p_how_checks
    """
    import subprocess

    ids = registry.get("entity_id").to_pandas()
    defined_in = {r.value: os.path.abspath(str(r.filepath)) for r in ids.itertuples() if _clean(r.filepath)}
    named: dict = {}
    if "source_file" in registry.component_types:
        for row in registry.get("source_file").to_pandas().to_dict("records"):
            if _clean(row.get("value")):
                named.setdefault(row["entity_id"], []).append(str(row["value"]).split("::")[0])
    covered = set()
    for i in tree["nodes"]:
        f = defined_in.get(i)
        if not f:
            continue
        covered.add(f)
        root = _repo_root(f)
        for rel in named.get(i, []):
            if root:
                covered.add(os.path.normpath(os.path.join(root, rel)))
    out = []
    for root in repo_roots:
        root = os.path.abspath(root)
        listed = subprocess.run(["git", "-C", root, "ls-files"], capture_output=True, text=True, check=True)
        for rel in listed.stdout.splitlines():
            path = os.path.join(root, rel)
            if not os.path.isfile(path):
                continue
            data = Path(path).read_bytes()
            if not data.strip() or b"\0" in data:
                continue
            if any(path == c or path.startswith(c + os.sep) for c in covered):
                continue
            out.append(dict(file=path, lines=data.count(b"\n") + (not data.endswith(b"\n"))))
    return out


def render_tree_html(tree: dict, title: str = "Tree") -> str:
    """Embed a tree (from `registry_to_tree` or `registry_to_how_tree`) into the drill-down viewer, returning standalone HTML.

    `tree` may instead be ``{"views": [{"label", "tree"}, ...]}``, as
    `render_trees_html` builds, for several trees behind a view switch.
    A tree's ``styles`` list adds rules for how its components look, and
    its ``rules`` say what it emphasises and filters (see `component_styles`).

    Components
    ----------
    - how: How is any entity hierarchy viewed in a browser?
    - how_parent: emc2p_drilldown_trees
    """
    tree = {**tree, "views": [{**v, "tree": styled_tree(v["tree"])} for v in tree["views"]]} if "views" in tree \
        else styled_tree(tree)
    data = json.dumps(tree, default=str).replace("</", "<\\/")
    html = HOW_TREE_TEMPLATE_PATH.read_text().replace(MATH_PLACEHOLDER, math_assets_html() if has_math(tree) else "", 1)
    html = html.replace(DATA_VIEWER_PLACEHOLDER, data_viewer_js(), 1).replace(DATA_PLACEHOLDER, data)
    return html.replace("<title>How Chain</title>", f"<title>{title}</title>")


_DIFF_FIELDS = ("question", "description", "note", "location", "components")


def _diff_value(node: dict, field: str):
    """A node's `field` as a diff compares it: components without their ``_`` keys, or the rows its other fields hold.

    So a component that only moved in its entity's list is no change.

    Components
    ----------
    - how_parent: __init__.diff_trees
    """
    if field != "components":
        return node.get(field) or None
    comps = {t: [{k: v for k, v in r.items() if not k.startswith("_")} for r in rows if not r.get("_in_fields")]
             for t, rows in (node.get("components") or {}).items()}
    return {t: rows for t, rows in comps.items() if rows} or None


def _tree_parents(tree: dict) -> dict:
    """``{child: [parent, ...]}`` of a tree's nodes.

    Components
    ----------
    - how_parent: emc2p_change_views
    """
    out: dict = {}
    for i, n in tree["nodes"].items():
        for c in n["children"]:
            out.setdefault(c, []).append(i)
    return out


def change_signature(change: str, old_node: dict | None, new_node: dict | None,
                     old_parents=(), new_parents=()) -> str:
    """Return a short, stable hash of one node's change: its kind plus the node's old and new content.

    The content is each of question, description, note, location and
    components, and the node's parents, on each side. Two identical
    changes give the same signature; any further change to the node gives
    a new one, so a viewer's "Viewed" check keyed to it resets.

    Components
    ----------
    - how: How does a "Viewed" check reset once the checked change is edited again?
    - how_parent: emc2p_change_views
    """

    def side(n, parents):
        if n is None:
            return None
        return {f: _diff_value(n, f) for f in _DIFF_FIELDS} | {"parents": sorted(parents)}

    blob = json.dumps([change, side(old_node, old_parents), side(new_node, new_parents)],
                      sort_keys=True, default=str)
    return hashlib.sha1(blob.encode()).hexdigest()[:12]


_BLOB_URL = re.compile(r"^(https://github\.com/[^/]+/[^/]+)/blob/([0-9a-f]+)/([^#]+)(?:#L(\d+))?$")


def _add_diff_urls(nodes: dict, old: dict, new: dict) -> None:
    """Give each added, removed or changed node a ``diff_url`` to its file (and line) in GitHub's compare view.

    The two commits compared are the ones each tree's ``source_url`` links
    are pinned to, per repository. An added node links to its new line
    (``R<line>``), a removed one to its old line (``L<line>``); a changed
    node links to its file in the diff, since its own line may lie outside
    the changed hunks.

    Components
    ----------
    - how: How does a reader jump from a changed node to the changed lines on GitHub?
    - how_parent: emc2p_change_code_views
    """
    def commits(tree):
        out = {}
        for n in tree["nodes"].values():
            m = _BLOB_URL.match(n.get("source_url") or "")
            if m:
                out.setdefault(m[1], m[2])
        return out

    base, head = commits(old), commits(new)
    for d in nodes.values():
        m = _BLOB_URL.match(d.get("source_url") or "") if d.get("change") else None
        if not m or m[1] not in base or m[1] not in head:
            continue
        repo, _, path, line = m.groups()
        side = {"added": "R", "removed": "L"}.get(d["change"])
        d["diff_url"] = (f"{repo}/compare/{base[repo]}...{head[repo]}#diff-"
                         + hashlib.sha256(path.encode()).hexdigest() + (f"{side}{line}" if side and line else ""))


def _diff_rows(root: str, base: str, head: str, path: str) -> list[tuple[str, int, int, str]]:
    """``(kind, old_line, new_line, text)`` for every line of ``git diff base head -- path``'s hunks.

    `kind` is ``" "``, ``"+"`` or ``"-"``; a removed line's new_line is the new
    line it sits before, and an added line's old_line the old line it sits before.

    Components
    ----------
    - how_parent: __init__.add_inline_diffs
    """
    import subprocess

    out = subprocess.run(["git", "-C", root, "diff", "--no-color", "-U3", base, head, "--", path],
                         capture_output=True, text=True, check=False).stdout
    rows, o, n = [], 0, 0
    for line in out.splitlines():
        m = re.match(r"^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@", line)
        if m:
            o, n = int(m[1]), int(m[2])
            rows.append(("@", o, n, ""))
        elif not rows or line.startswith(("\\", "+++", "---")):
            continue
        elif line[:1] == "+":
            rows.append(("+", o, n, line[1:])); n += 1
        elif line[:1] == "-":
            rows.append(("-", o, n, line[1:])); o += 1
        else:
            rows.append((" ", o, n, line[1:])); o += 1; n += 1
    return rows


def add_inline_diffs(tree: dict, checkouts: list[str], max_lines: int = 300) -> dict:
    """Give each added, removed or changed node of a `diff_trees` overlay the slice of the git diff behind it.

    A node's span runs from its own line to just before the next node's line
    in the same file (or the file's end), on the new side for added and changed
    nodes and the old side for removed ones. Its ``inline_diff`` is that span's
    lines from ``git diff`` between the two commits its ``diff_url`` compares,
    as ``[kind, line, text]`` rows (kind ``+``, ``-``, `` `` or ``@`` for a gap),
    capped at `max_lines`; nodes whose span holds no changed line get none.
    `checkouts` are local clones of the repositories the links point to.

    Components
    ----------
    - how: How does a reader see a change's own lines without leaving the tree?
    - how_parent: emc2p_change_code_views
    """
    from .source_links import _repo_info

    roots = {}
    for c in checkouts:
        info = _repo_info(os.path.abspath(c))
        if info:
            roots[info["url"].rstrip("/")] = os.path.abspath(c)
    starts: dict = {}
    for d in tree["nodes"].values():
        m = _BLOB_URL.match(d.get("source_url") or "")
        if m and m[4]:
            starts.setdefault((m[1], m[2], m[3]), set()).add(int(m[4]))
    cache: dict = {}
    for d in tree["nodes"].values():
        m = _BLOB_URL.match(d.get("source_url") or "") if d.get("change") else None
        c = re.match(r"^(.+)/compare/([0-9a-f]+)\.\.\.([0-9a-f]+)#", d.get("diff_url") or "")
        if not (m and m[4] and c and m[1] in roots):
            continue
        repo, sha, path, start = m[1], m[2], m[3], int(m[4])
        later = [s for s in starts[(repo, sha, path)] if s > start]
        end = min(later) - 1 if later else float("inf")
        key = (repo, c[2], c[3], path)
        if key not in cache:
            cache[key] = _diff_rows(roots[repo], c[2], c[3], path)
        old_side = d["change"] == "removed"
        rows, out, gap = cache[key], [], False
        for kind, o, n, text in rows:
            at = o if old_side else n
            if kind == "@" or not start <= at <= end:
                gap = bool(out)
                continue
            if gap:
                out.append(["@", at, ""]); gap = False
            out.append([kind, at, text])
        if any(r[0] in "+-" for r in out):
            d["inline_diff"] = out[:max_lines] + ([["@", 0, f"... {len(out) - max_lines} more lines"]] if len(out) > max_lines else [])
    return tree


# A line that only carries how-graph data: a how or how_parent entry (docstring,
# YAML or __iacs__ dict), the dict's braces, a Components header, or blank.
_HOW_LINE = re.compile(r"""^\s*(?:(?:-\s*)?["']?how(?:_parent)?["']?\s*:.*|__iacs__\s*=\s*\{|\},?|Components|-{5,}|#.*|)\s*$""")
# A how-graph group node's own lines in YAML: its name and its description.
_HOW_GROUP_LINE = re.compile(r"^(?:[A-Za-z_][\w.]*:|\s*-\s*description:.*)\s*$")


def _how_lines_only(rows: list) -> bool:
    """Whether a change's ``+``/``-`` rows only add, move or drop how entries, once a docstring reflowed to hold them is set aside.

    A one-line docstring opened up for a Components section shows as its
    line removed and re-added without the closing quotes, plus a lone
    closing ``\"\"\"``; those pairs and quote-only lines don't count.

    Components
    ----------
    - how_parent: __init__.mark_how_only
    """
    norm = lambda t: t.replace('"""', "").strip()
    added = [norm(r[2]) for r in rows if r[0] == "+"]
    for r in rows:
        if r[0] == "-" and not _HOW_LINE.match(r[2]):
            if norm(r[2]) not in added:
                return False
            added.remove(norm(r[2]))
    return all(_HOW_LINE.match(t) for t in added)


def mark_how_only(tree: dict) -> dict:
    """Flag each change that only adds or moves how-graph data with ``how_only``.

    Not part of the default build: apps/entity_graph/mark_viewed_once.py uses
    it to check off the changes found once, as a one-time manual toggle.

    That is a changed node whose changed lines are all how/how_parent
    entries, one whose only change is its parents (moved under another
    node), or an added group node made of nothing but its name,
    description and how entries. Needs ``inline_diff`` (`add_inline_diffs`).

    Components
    ----------
    - how: How are changes that only add or move how-graph data told apart from the rest?
    - how_parent: emc2p_change_code_views
    """
    for d in tree["nodes"].values():
        rows = [r for r in d.get("inline_diff", []) if r[0] in "+-"]
        if d.get("change") == "changed":
            only = _how_lines_only(rows) if rows else set(d.get("was") or {}) == {"parents"}
        elif d.get("change") == "added":
            only = bool(rows) and all(r[0] == "+" and (_HOW_LINE.match(r[2]) or _HOW_GROUP_LINE.match(r[2])) for r in rows) \
                and not (d.get("location") or "").split("::")[0].endswith(".py")
        else:
            only = False
        if only:
            d["how_only"] = True
    return tree


def diff_trees(old: dict, new: dict) -> dict:
    """Overlay two versions of a tree (from `registry_to_how_tree` or `registry_to_tree`) into one.

    Every node of `new` keeps its place; every node only in `old` comes
    back under its old parents. Each node gets a ``change``: ``"added"``
    (only in `new`), ``"removed"`` (only in `old`), ``"changed"`` (its
    question, description, note, location, components or parents
    differ), or None. A changed node's ``was`` holds the old value of each
    field that differs (components as the list of changed types, parents
    as names). Nodes are matched by id, so a renamed or moved file shows
    as a removal plus an addition; a different ``path`` alone is not a
    change. Every added, removed or changed node also gets a ``change_sig`` (`change_signature`), which the viewer's
    "Viewed" checks are keyed to, and a ``diff_url`` (`_add_diff_urls`)
    when both trees carry GitHub source links. The viewer bolds the route
    down to every change not yet viewed (`component_styles.DEFAULT_RULES`).

    Components
    ----------
    - how: How does a reader see what changed between two versions, anchored in the needs each change serves?
    - how_parent: emc2p_change_views
    """
    on, nn = old["nodes"], new["nodes"]
    op, np_ = _tree_parents(old), _tree_parents(new)
    nodes: dict = {}
    for i, n in nn.items():
        d = dict(n, children=list(n["children"]), change=None)
        if i not in on:
            d["change"] = "added"
        else:
            was = {}
            for f in _DIFF_FIELDS:
                a, b = _diff_value(on[i], f), _diff_value(n, f)
                if f == "components":
                    a, b = a or {}, b or {}
                    types = sorted(t for t in set(a) | set(b) if a.get(t) != b.get(t))
                    if types:
                        was[f] = types
                elif a != b:
                    was[f] = a
            if sorted(op.get(i, [])) != sorted(np_.get(i, [])):
                was["parents"] = [on[p]["name"] for p in op.get(i, []) if p in on]
            if was:
                d["change"], d["was"] = "changed", was
        if d["change"]:
            d["change_sig"] = change_signature(d["change"], on.get(i), n, op.get(i, []), np_.get(i, []))
        nodes[i] = d
    for i, n in on.items():
        if i not in nn:
            nodes[i] = dict(n, children=list(n["children"]), change="removed",
                            change_sig=change_signature("removed", n, None, op.get(i, [])))
    for i, n in on.items():
        for c in n["children"]:
            if c not in nn and c not in nodes[i]["children"]:
                nodes[i]["children"].append(c)
    root = new["root"]
    if old["root"] != root and old["root"] in nodes and old["root"] not in nn:
        nodes[root]["children"].append(old["root"])
    _add_diff_urls(nodes, old, new)
    return dict(new, root=root, nodes=nodes, diff=True)


def render_trees_html(views, title: str = "Trees", pages=(), bookmarks=(), keys=None) -> str:
    """Embed several trees in one drill-down page with a view switch; `views` is ``[(label, tree), ...]``.

    `pages` (``[(label, href), ...]``) adds tabs that open sibling pages, such as
    the infrastructure tower published next to this one. `bookmarks`
    (``[(label, node name), ...]``) are added to each viewer's own
    bookmarks once; one they remove stays removed. Raises ValueError for
    one that doesn't name exactly one node of its view. `keys`
    (``{label: key}``) gives a view a lasting name that viewers' bookmarks
    and viewed marks are kept under, for one whose label changes.

    Components
    ----------
    - how: How can several hierarchies share one page, a switch away?
    - how_parent: emc2p_multi_view_pages
    """
    keys, marks = keys or {}, []
    trees = {keys.get(label, label): tree for label, tree in views}
    for label, name in bookmarks:
        ids = [i for i, n in trees.get(label, {"nodes": {}})["nodes"].items() if n["name"] == name]
        if len(ids) != 1:
            raise ValueError(f"the bookmark {name!r} names {len(ids)} nodes on the tab {label!r}, not one")
        marks.append({"view": label, "id": ids[0], "name": name})
    return render_tree_html({"views": [{"label": label, "tree": tree} | ({"key": keys[label]} if label in keys else {})
                                       for label, tree in views], "bookmarks": marks,
                             "pages": [{"label": label, "href": href} for label, href in pages]}, title)


def render_how_tree_html(tree: dict, title: str = "How Chain") -> str:
    """Embed `tree` into the drill-down viewer, returning standalone HTML.

    Components
    ----------
    - how: How is the how graph viewed?
    - how_parent: emc2p_how_tree_views
    """
    return render_tree_html(tree, title)
