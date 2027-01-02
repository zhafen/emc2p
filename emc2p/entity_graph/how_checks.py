"""The how rules checked across a how graph, and every line of a repository checked for a place in it.

Components
----------
- how: How are broken rules and unplaced lines found?
- how_parent: emc2p_how_checks
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from .common import _clean
from .how_tree import registry_to_how_tree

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
    - how_parent: how_checks.audit_how_tree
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
    - how_parent: how_checks.audit_how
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
    - how_parent: entity_graph.how_checks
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
    - how_parent: entity_graph.how_checks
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
    - how_parent: entity_graph.how_checks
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
