"""Entity-graph export: a registry's entities, components and `*_eid` links
as nodes/edges, plus a self-contained mobile HTML viewer for them.

Works on any live registry (e.g. an MCP session's open Registrar), so the
view matches the running state without re-ingesting a manifest.

Components
----------
- how: How do people browse what a registry holds?
- how_parent: emc2p_visualization
"""

from __future__ import annotations

import json
import math
import os
import re
from pathlib import Path
from typing import Any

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
    """
    data = json.dumps(graph, default=str).replace("</", "<\\/")
    return TEMPLATE_PATH.read_text().replace(DATA_PLACEHOLDER, data)


def write_graph(registry, output_path: str | Path) -> Path:
    """Write `registry`'s graph to `output_path`: JSON if it ends in
    `.json`, otherwise the HTML viewer.

    Components
    ----------
    - how: How is the entity graph saved?
    """
    path = Path(output_path)
    graph = registry_to_graph(registry)
    text = json.dumps(graph, default=str) if path.suffix == ".json" else render_graph_html(graph)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


HOW_TREE_TEMPLATE_PATH = Path(__file__).parent / "how_tree.html"

# Tests in a file or directory named like this are human-validated (extra carefully
# verified, e.g. tests/test_human_validated/ or test_acceptance.py) and shown apart.
VALIDATED_TEST_PREFIXES = ("test_human_validated", "test_acceptance")


def _is_validated_location(loc: str | None) -> bool:
    """True if any path segment of `loc` (``path::name``) starts with a VALIDATED_TEST_PREFIXES entry."""
    if not loc:
        return False
    path = loc.split("::", 1)[0].split(":", 1)[-1]
    return any(Path(part).stem.startswith(VALIDATED_TEST_PREFIXES) for part in Path(path).parts)


def _py_module(key: str, filepath: str) -> str:
    """The module part of a Python entity's dotted `key`, matched against its `filepath`."""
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
    """Rough object kind for display: concept, file, definition, module, class, function, variable."""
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


def registry_to_how_tree(registry, root: str | None = None) -> dict:
    """Convert `registry`'s how graph to `{"root": id, "nodes": {id: {...}}}`.

    Each entity names its parent with a ``how_parent`` component and its
    own need with a ``how`` question (shown on its card); an entity may
    have several parents (e.g. one project adopting another's entity via
    ``same_as``), making the graph a DAG. A Python entity (class,
    function) with no ``how_parent`` falls back to the module or class
    that contains it, as does a stand-in for a Python variable (one whose
    ``source_file`` is ``path.py::Name``). Children keep registry row order. ``test``
    components (``source`` = a test, ``value`` = what it tests) and
    ``tests`` components (owned by the test, ``value`` = what it tests;
    hand-written) become each node's ``tests`` list; the hand-written ones
    are also listed in ``hand_tests``. `root` is an entity key (e.g.
    ``emc2p_mission``) or a list of them; by default, every entity
    with children but no parent. Several roots hang under one virtual
    root node, ``__how_root__``.

    Components
    ----------
    - how: How does the how graph become a drill-down tree?
    """
    ids = registry.get("entity_id").to_pandas()
    info = {}
    for r in ids.itertuples():
        key = str(r.path).split(":", 1)[1] if ":" in str(r.path) else str(r.path)
        info[r.value] = dict(key=key, file=_clean(r.filepath) or "")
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
        keys = [root] if isinstance(root, str) else list(root)
        roots = [next(i for i, d in info.items() if d["key"] == k) for k in keys]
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
                        location=loc, children=children.get(n, []), tests=tests_of.get(n, []),
                        hand_tests=hand_of.get(n, []), validated=_is_validated_location(loc))
        stack.extend(reversed(children.get(n, [])))
    return dict(root=root_id, nodes=nodes)


_HOW_STOPWORDS = {"a", "an", "the", "of", "to", "and", "or", "for", "in", "on", "by", "is", "it", "py"}


_IRREGULAR = {"found": "find", "made": "make", "built": "build", "ran": "run", "written": "write",
              "wrote": "write", "chosen": "choose", "chose": "choose", "kept": "keep", "held": "hold",
              "got": "get", "gotten": "get", "saw": "see", "seen": "see", "sent": "send", "told": "tell"}


def _stem(word: str) -> str:
    """Base form for irregular verbs (``found`` -> ``find``); other words pass through."""
    return _IRREGULAR.get(word, word)


def _same_word(a: str, b: str) -> bool:
    """Whether two stems are one word: equal, or sharing a prefix of 5 letters (or all of a shorter one)."""
    if a == b:
        return True
    shorter = min(len(a), len(b))
    if shorter < 3:
        return False
    return len(os.path.commonprefix([a, b])) >= min(5, shorter)


def _words(text: str) -> list[str]:
    """Lower-case words of `text`, splitting snake_case, camelCase, dots and dashes."""
    text = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", text)
    return [w for w in re.split(r"[^a-z0-9]+", text.lower()) if w]


def _name_stems(node: dict, prefixes: tuple[str, ...]) -> set[str]:
    """Significant stems of a how-tree node's own name, project prefix removed."""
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


def audit_how_tree(tree: dict) -> list[dict]:
    """Check every ``how`` question in `tree` (from `registry_to_how_tree`) against the how rules.

    1. ``how_form``: a question starts with "How" and ends with one "?" --
       it asks how an outside need gets met.
    2. ``self_reference`` / ``child_reference``: a question never names its
       own entity or one of its children (every significant word of the
       name appearing, as the same word or one sharing its first five
       letters, e.g. ``save``/``saved``) -- the need comes from outside, so
       naming the answer would loop back on itself.

    Names are compared without their project prefix, taken from each root
    (``acme_mission`` -> ``acme_``). Returns one dict per violation:
    ``id``, ``name``, ``question``, ``rule`` and ``detail``.
    """
    nodes = tree["nodes"]
    roots = nodes[tree["root"]]["children"] if tree["root"] == "__how_root__" else [tree["root"]]
    prefixes = tuple(sorted({nodes[r]["name"].rsplit("_", 1)[0] + "_" for r in roots if "_" in nodes[r]["name"]},
                            key=len, reverse=True))
    out = []
    for i, n in nodes.items():
        q = n.get("question")
        if not q:
            continue
        if not q.startswith("How ") or not q.endswith("?") or q.count("?") != 1:
            out.append(dict(id=i, name=n["name"], question=q, rule="how_form",
                            detail='must start with "How" and end with one "?"'))
        said = {_stem(w) for w in _words(q)[1:]}  # past the leading "How"
        def named(stems):
            return bool(stems) and all(any(_same_word(t, w) for w in said) for t in stems)

        own = _name_stems(n, prefixes)
        if named(own):
            out.append(dict(id=i, name=n["name"], question=q, rule="self_reference", detail=n["name"]))
        for c in n["children"]:
            if named(_name_stems(nodes[c], prefixes)):
                out.append(dict(id=i, name=n["name"], question=q, rule="child_reference", detail=nodes[c]["name"]))
    return out


def render_how_tree_html(tree: dict, title: str = "How Chain") -> str:
    """Embed `tree` into the drill-down viewer, returning standalone HTML.

    Components
    ----------
    - how: How is the how graph viewed?
    """
    data = json.dumps(tree, default=str).replace("</", "<\\/")
    html = HOW_TREE_TEMPLATE_PATH.read_text().replace(DATA_PLACEHOLDER, data)
    return html.replace("<title>How Chain</title>", f"<title>{title}</title>")
