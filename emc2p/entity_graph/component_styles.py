"""How the drill-down viewer styles each component box, as data.

The viewer draws every component the same way. What sets one apart (an
open question, a selected solution) is a list of rules, resolved here for
each component when a page is rendered; an entity's own look then follows
from its components. A page builder adds rules of its own, applied after
`DEFAULT_STYLES`, under the tree's ``styles`` key::

    tree["styles"] = [{"type": "ticket", "when": {"state": "blocked"}, "tone": "attention", "badge": "blocked ticket"}]

A rule applies to the components of its ``type`` (a name or a list of
names; every type when left out) whose fields match ``when``: each field
equals the given value, or one of a list of them, where None matches a
field that is absent. Later rules override earlier ones key by key, and
None clears a key. A rule may set:

- ``tone``: one of `TONES`, which the page turns into colors.
- ``label``: a short text on the box. The fields its rule matched aren't
  listed again below it.
- ``badge``: a short text beside the entity's name. In the ``attention``
  tone it names what is counted (singular), there and on every ancestor.
- ``hint``: a line beside the label.
- ``labels``: ``{field: text}`` shown instead of a field's name; an empty text shows none.
- ``order``: a number (default 0); lower comes first.
- ``open``: whether the type's section starts open. Short sections do by default.
- ``anchor``: the start of the box's element id, instead of the type name.
- ``rich``: fields shown as light Markdown with math (``DataViewer.richText``) instead of plain text.

What a view emphasises and filters is a second short list, its rules: the
tree's ``rules`` key, else `DEFAULT_RULES`. A rule matches by ``type`` and
``when`` as above, and says any of::

    {"type": "question", "when": {"status": ["open", None]}, "label": "Open questions",
     "filter": "only", "on": False, "emphasise": "open question"}

- ``filter``: a switch named ``label``. ``only`` keeps the matching nodes
  and those above them; ``hide`` drops a node once every component of the
  type, there and below, matches. ``on`` starts the switch on, and ``tone`` colors it.
- ``own``: a ``hide`` filter drops only nodes that match themselves, once
  everything below them matches too, and the cards' counts leave them out.
- ``flat``: an ``only`` filter lists its matches directly, without the nodes above them.
- ``emphasise``: the singular noun matches are counted by, in the
  ``attention`` tone: on their node, every node above, the view's tab, and
  a banner that steps through them.
- ``bold``: the names on the way down to a match are bold.

Type ``change`` is a node's change in a change view, with a ``value``
(added, removed, changed) and whether it is ``viewed``; type ``definition``
is the component type a node ``defines``, as its ``value``; type ``*``, for a
filter, stands for one rule per component type.

Components
----------
- how: How do differences between kinds of component stay data rather than code?
- how_parent: render_tree_html
"""

from __future__ import annotations

import json

TONES = ("attention", "pending", "good", "quiet")  # strongest first
_SETTINGS = {"tone", "label", "badge", "hint", "labels", "order", "open", "anchor", "rich"}

DEFAULT_STYLES = [
    {"type": "how", "order": -50},
    {"type": "description", "order": -40},
    {"type": "image", "order": -35, "open": True},
    {"type": "question", "order": -20, "anchor": "q", "labels": {"suggestion": "suggested"},
     "rich": ["value", "suggestion", "answer"]},
    {"type": "question", "when": {"status": ["open", None]}, "label": "Open question", "hint": "Comment on this block to answer it.", "order": -30},
    {"type": "question", "when": {"status": "answered"}, "tone": "quiet", "label": "Answered"},
    {"type": "topic", "order": -10, "open": True, "labels": {"prompt": "", "prompt_time": "time"},
     "rich": ["prompt", "response"]},
    {"type": "topic", "when": {"response": None}, "tone": "pending", "label": "No response yet"},
    {"type": "solution", "when": {"selected": [False, None]}, "tone": "quiet", "label": "Not selected", "badge": "not selected"},
    {"type": "solution", "when": {"selected": True}, "tone": "good", "label": "✓ Selected", "badge": "✓ selected"},
    {"type": "agent_working", "tone": "pending", "label": "Agent working", "badge": "agent working", "order": -55,
     "open": True, "labels": {"value": ""}},
    # How far along something is (time_dimension'd, so only its latest row is current; older ones are marked _past).
    {"type": "work_state", "order": -60, "labels": {"value": "state"}},
    {"type": "work_state", "when": {"value": "in review"}, "tone": "good", "label": "✓ In review",
     "badge": "in review", "hint": "Awaiting review: add a done row to close it out."},
    {"type": "work_state", "when": {"value": "done"}, "tone": "quiet", "label": "Done", "badge": "done"},
    {"type": "work_state", "when": {"value": "removed"}, "tone": "quiet", "label": "Removed", "badge": "removed"},
    {"type": "work_state", "when": {"value": "blocked"}, "tone": "pending", "label": "Blocked", "badge": "blocked"},
    {"type": "work_state", "when": {"value": "in progress"}, "label": "In progress"},
    {"type": "work_state", "when": {"value": "new"}, "label": "New"},
    {"type": "work_state", "when": {"_past": True}, "tone": None, "badge": None, "hint": None,
     "label": "Earlier state", "order": -55},
    {"type": "undocumented", "tone": "quiet", "label": "Undocumented", "badge": "undocumented", "order": 40},
    {"type": ["how_parent", "calls", "imports"], "order": 50, "open": False},
]

_RULE_KEYS = {"type", "when", "label", "filter", "on", "tone", "emphasise", "bold", "flat", "own"}
# A rule whose type a tree doesn't hold does nothing, so one list serves every view.
DEFAULT_RULES = [
    {"type": "change", "label": "Changes only", "filter": "only"},
    {"type": "change", "when": {"viewed": True}, "label": "Hide viewed", "filter": "hide"},
    {"type": "change", "when": {"viewed": False}, "bold": True},
    {"type": "definition", "label": "Component types", "filter": "only", "flat": True},
    {"type": "work_state", "when": {"value": "in review", "_past": None}, "label": "In review", "filter": "only", "tone": "good"},
    {"type": "question", "when": {"status": ["open", None]}, "label": "Open questions", "filter": "only"},
    {"type": "agent_working", "label": "Agent working", "filter": "only"},
    {"type": "undocumented", "label": "Hide undocumented", "filter": "hide", "own": True, "on": True},
]


def _value(row: dict, field: str):
    """`row`'s value for `field`, with an empty text read as absent.

    Components
    ----------
    - how_parent: resolve_style
    """
    v = row.get(field)
    return None if v == "" else v


def _matches(rule: dict, component_type: str, row: dict) -> bool:
    """Whether `rule` applies to a `component_type` component with `row`'s fields.

    Components
    ----------
    - how_parent: resolve_style
    """
    types = rule.get("type")
    if types is not None and component_type not in ([types] if isinstance(types, str) else types):
        return False
    return all(_value(row, f) in (want if isinstance(want, list) else [want]) for f, want in rule.get("when", {}).items())


def check_styles(rules: list[dict], view_rules: list[dict] = ()) -> None:
    """Raise ValueError for a style or view rule with an unknown key or value, which would otherwise just do nothing.

    Components
    ----------
    - how: How does a misspelled styling rule get noticed?
    - how_parent: styled_tree
    """
    for rule in rules:
        unknown = set(rule) - _SETTINGS - {"type", "when"}
        if unknown:
            raise ValueError(f"unknown key {sorted(unknown)} in style rule {rule}")
        if rule.get("tone") not in (None, *TONES):
            raise ValueError(f"unknown tone {rule['tone']!r} in style rule {rule}; expected one of {TONES}")
    for rule in view_rules:
        unknown = set(rule) - _RULE_KEYS
        if unknown or "type" not in rule:
            raise ValueError(f"unknown key {sorted(unknown)} or no type in view rule {rule}")
        if rule.get("filter") not in (None, "only", "hide") or rule.get("tone") not in (None, *TONES):
            raise ValueError(f"unknown filter or tone in view rule {rule}")
        if rule.get("filter") and rule["type"] != "*" and not rule.get("label"):
            raise ValueError(f"a filter needs a label in view rule {rule}")
        if rule.get("flat") and rule.get("filter") != "only":
            raise ValueError(f"only an `only` filter can be flat, in view rule {rule}")
        if rule.get("own") and rule.get("filter") != "hide":
            raise ValueError(f"only a `hide` filter can be own, in view rule {rule}")
        if rule.get("emphasise") and rule["type"] in ("change", "definition", "*"):
            raise ValueError(f"only components can be emphasised, in view rule {rule}")


def resolve_style(rules: list[dict], component_type: str, row: dict) -> dict:
    """The settings `rules` give one component, plus ``said``: the fields its label already covers.

    Components
    ----------
    - how: How do several rules for one component become one look?
    """
    out: dict = {}
    for rule in rules:
        if not _matches(rule, component_type, row):
            continue
        for k in _SETTINGS & set(rule):
            out[k] = {**(out.get(k) or {}), **(rule[k] or {})} if k == "labels" else rule[k]
        if "label" in rule:
            out["said"] = sorted(f for f in rule.get("when", {}) if _value(row, f) is not None) if rule["label"] else None
    if out.get("tone") == "attention" and not out.get("badge"):
        out["badge"] = out.get("label") or component_type  # it is counted, so it needs a name
    return {k: v for k, v in out.items() if v not in (None, [], {})}


def entity_style(styles: list[tuple[str, dict]]) -> dict:
    """An entity's ``tone`` and ``badges`` from its components' ``(type, resolved style)`` pairs.

    The tone is the strongest among the components. Each component type
    adds one badge, its strongest, with the number of components sharing it.

    Components
    ----------
    - how: How does an entity's look follow from the parts inside?
    - how_parent: styled_tree
    """
    rank = {t: i for i, t in enumerate((*TONES, None))}
    tones = [s.get("tone") for _, s in styles]
    by_type: dict = {}
    for t, s in styles:
        if s.get("badge"):
            by_type.setdefault(t, []).append((s.get("tone"), s["badge"]))
    badges = []
    for found in by_type.values():
        tone, text = min(found, key=lambda b: rank[b[0]])
        badges.append(dict(text=text, tone=tone, count=found.count((tone, text))))
    return dict(tone=min(tones, key=rank.get, default=None), badges=sorted(badges, key=lambda b: rank[b["tone"]]))


def _with_older_fields(node: dict) -> dict:
    """`node`'s components, plus what older tree data (or a made-up node) holds only as node fields.

    That is its description and note, and an ``open_questions`` count with no question listed.

    Components
    ----------
    - how_parent: styled_tree
    """
    comps = {t: list(rows) for t, rows in (node.get("components") or {}).items()}
    texts = {v for rows in comps.values() for r in rows for v in r.values() if isinstance(v, str)}
    for f in ("description", "note"):
        if node.get(f) and node[f] not in texts:
            comps.setdefault(f, []).append({"value": node[f]})
    return comps


def styled_tree(tree: dict) -> dict:
    """A copy of `tree` for the viewer, with every component's and entity's style resolved.

    The distinct resolved styles are listed under ``component_styles``, and
    each component row names its own by position as ``_style``. Each node
    gets a ``tone`` and ``badges`` (`entity_style`). Styles are
    `DEFAULT_STYLES`, what the view's ``rules`` (else `DEFAULT_RULES`)
    emphasise, then the tree's own ``styles``.

    Components
    ----------
    - how: How does a page get every component's look worked out before opening?
    """
    own, view = tree.get("styles") or [], tree.get("rules", DEFAULT_RULES)
    check_styles(own, view)
    loud = [{"type": r["type"], "when": r.get("when", {}), "tone": "attention", "badge": r["emphasise"]} for r in view if r.get("emphasise")]
    rules, known, nodes = DEFAULT_STYLES + loud + own, {}, {}
    for i, n in tree["nodes"].items():
        comps, styles = _with_older_fields(n), []
        for t, rows in comps.items():
            for at, row in enumerate(rows):
                style = resolve_style(rules, t, row)
                styles.append((t, style))
                rows[at] = {**row, "_style": known.setdefault(json.dumps(style, sort_keys=True), len(known))}
        if n.get("open_questions") and "question" not in comps:
            styles += [("question", resolve_style(rules, "question", {}))] * n["open_questions"]
        nodes[i] = {**n, "components": comps, **entity_style(styles)}
    return {**tree, "nodes": nodes, "rules": view, "component_styles": [json.loads(s) for s in known]}
