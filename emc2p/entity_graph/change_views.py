"""Two versions of a tree overlaid: what changed on each node, with the code lines behind it.

Components
----------
- how: How are two versions laid over each other, with the code behind each difference?
- how_parent: emc2p_change_views
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
from pathlib import Path

from ..tree_changes import FIELDS, CodeChanges, field_value, node_changes, parents_of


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
    - how_parent: entity_graph.change_views
    """

    def side(n, parents):
        if n is None:
            return None
        return {f: field_value(n, f) for f in FIELDS} | {"parents": sorted(parents)}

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


def add_inline_diffs(tree: dict, checkouts: list[str], max_lines: int = 300) -> dict:
    """Give each added, removed or changed node of a `diff_trees` overlay its own lines of the code diff.

    They come from the two commits its ``diff_url`` compares. A Python
    function, class or variable has the lines that belong to it and a module
    those outside of these (`emc2p.tree_changes.own_lines`); a node that links to
    any other file as a whole has all of its lines. Anything else, such as an entry of a YAML
    file, has the lines from its own to just before the next node's in the same file.
    Its ``inline_diff`` is ``[kind, line, text]`` rows (kind ``+``, ``-``, `` `` or ``@`` for a gap),
    numbered as in the new file, or the old one for a removed node, and
    capped at `max_lines`; nodes without a changed line get none.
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
    compared: dict = {}
    for d in tree["nodes"].values():
        m = _BLOB_URL.match(d.get("source_url") or "") if d.get("change") else None
        c = re.match(r"^(.+)/compare/([0-9a-f]+)\.\.\.([0-9a-f]+)#", d.get("diff_url") or "")
        if not (m and c and m[1] in roots):
            continue
        repo, sha, path, line = m.groups()
        if (key := (repo, c[2], c[3])) not in compared:
            compared[key] = CodeChanges(Path(roots[repo]), c[2], c[3])
        code, gone = compared[key], d["change"] == "removed"
        if not code.differs(path):
            continue
        at = 1 if gone else 2  # where a row has its line on the side of the node
        name = code.name_at(path, int(line), now=not gone) if line else "" if d.get("kind") == "module" else None
        if name is not None:
            rows = code.rows(path, name, context=3) or []
        else:
            first = int(line or 0)
            last = min((s for s in starts[repo, sha, path] if s > first), default=math.inf) if line else math.inf
            rows = [r for r in code.file_rows(path) if r[0] == "@" or r[0] and first <= r[at] < last]
        out, gap = [], False
        for r in rows:
            if r[0] == "@":
                gap = bool(out)
                continue
            if gap:
                out.append(["@", r[at], ""])
                gap = False
            out.append([r[0], r[at], r[3]])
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
    - how_parent: change_views.mark_how_only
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
    differ; see `emc2p.tree_changes.node_changes`), or None. A changed node's ``was`` holds the old value of each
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
    - how_parent: entity_graph.change_views
    """
    on, nn = old["nodes"], new["nodes"]
    op, np_ = parents_of(on), parents_of(nn)
    nodes = {i: dict(n, children=list(n["children"]), change=None) for i, n in [*nn.items(), *((i, n) for i, n in on.items() if i not in nn)]}
    for i, (change, was) in node_changes(old, new).items():
        nodes[i]["change"] = change
        if was:
            nodes[i]["was"] = was | ({"parents": [on[p]["name"] for p in was["parents"]]} if "parents" in was else {})
        nodes[i]["change_sig"] = change_signature(change, on.get(i), nn.get(i), op.get(i, ()), np_.get(i, ()))
    for i, n in on.items():
        for c in n["children"]:
            if c not in nn and c not in nodes[i]["children"]:
                nodes[i]["children"].append(c)
    root = new["root"]
    if old["root"] != root and old["root"] in nodes and old["root"] not in nn:
        nodes[root]["children"].append(old["root"])
    _add_diff_urls(nodes, old, new)
    return dict(new, root=root, nodes=nodes, diff=True)
