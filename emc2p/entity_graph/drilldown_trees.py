"""Any hierarchy in a registry as a drill-down tree, with the components of each entity on its node.

Components
----------
- how: How does any hierarchy of entities become data to browse level by level?
- how_parent: emc2p_drilldown_trees
"""

from __future__ import annotations

from collections import Counter

from .common import _clean


def _root_ids(info: dict, root) -> list:
    """Ids of the root keys in `root` (one key or a list), skipping keys no entity has.

    A key can be missing on purpose, e.g. when building an older version
    that predates one project's root; raises if none is found.

    Components
    ----------
    - how_parent: drilldown_trees.registry_to_tree
    """
    keys = [root] if isinstance(root, str) else list(root)
    by_key = {d["key"]: i for i, d in info.items()}
    found = [by_key[k] for k in keys if k in by_key]
    if not found:
        raise ValueError(f"none of the root keys {keys} is an entity")
    return found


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
    - how_parent: drilldown_trees.registry_to_tree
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
    - how_parent: entity_graph.drilldown_trees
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
    - how_parent: entity_graph.drilldown_trees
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
    - how_parent: drilldown_trees.registry_to_tree
    """
    for t in STATE_TYPES:
        rows = node["components"].get(t)
        if not rows:
            continue
        rows.sort(key=lambda r: (r.get("time") is not None, str(r.get("time") or "")))
        for r in rows[:-1]:
            r["_past"] = True
        node["state"] = rows[-1].get("value")
