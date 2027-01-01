"""A whiteboard page: boxes placed freely, drawn from a manifest.

Each entity with a ``box_title`` is a box and each with a ``group_label`` a small label, both
centered on their ``position``. Each ``connects_to`` is a line behind the boxes. The component
types are in whiteboard_types.yaml, next to this file. The page takes its styles from the
Commons page it belongs to, so the colors stay the same.

Components
----------
- how: How are loose ideas laid out freely, with related ones close together?
- how_parent: entity_graph.__init__
- source_file: emc2p/entity_graph/whiteboard_types.yaml
"""
from __future__ import annotations

import re
from html import escape
from pathlib import Path

from emc2p.registrar import Registrar

TYPES = Path(__file__).resolve().with_name("whiteboard_types.yaml")
MARGIN = 100  # pixels kept right of and below the outermost centers
STYLE = """<style>
.scroll { overflow-x: auto; padding: 8px 16px 40px; }
.board { position: relative; margin: 0 auto; }
.board svg { position: absolute; inset: 0; }
.board line { stroke: var(--muted); stroke-width: 1.5; }
.at { position: absolute; transform: translate(-50%, -50%); }
.box { width: 210px; padding: 10px 14px; background: var(--surface); border: 1px solid var(--t, var(--line)); border-radius: 10px; }
.box b { display: block; font-size: 15px; }
.box p { margin: 2px 0 0; }
.box .status { margin-top: 6px; font-weight: 600; color: var(--t); }
.group { font-weight: 600; font-size: 13px; color: var(--muted); white-space: nowrap; }
.home { display: inline-block; padding: 8px 0; color: var(--accent); text-decoration: none; font-weight: 600; }
</style>"""


def read_board(drawing: str | Path) -> tuple[dict, list]:
    """The entities of the manifest file `drawing`, by id with their components' rows, and the pairs of ids that a line joins.

    Raises ValueError for a box without a position, and for a line to something that is not on the whiteboard.

    Components
    ----------
    - how: How do entries of a manifest become boxes, labels and lines?
    - how_parent: emc2p.entity_graph.whiteboard
    """
    registry = Registrar.from_manifest([str(TYPES), str(drawing)]).registry
    rows = {kind: registry.get(kind).to_pandas()
            for kind in ("position", "box_title", "box_line", "box_status", "group_label", "connects_to")}
    rows = {kind: table.sort_values("component_index") if len(table) else table for kind, table in rows.items()}
    items = {r.entity_id: {"x": int(r.x), "y": int(r.y)} for r in rows["position"].itertuples()}
    for kind in ("box_title", "box_line", "box_status", "group_label"):
        for r in rows[kind].itertuples():
            if r.entity_id not in items:
                raise ValueError(f"the {kind} {r.value!r} has no position")
            items[r.entity_id].setdefault(kind, []).append((r.value, getattr(r, "tone", None)))
    for r in rows["connects_to"].itertuples():
        if r.value_eid not in items:
            raise ValueError(f"connects_to {r.value!r} names no box on the whiteboard")
    return items, [(r.entity_id, r.value_eid) for r in rows["connects_to"].itertuples()]


def render_board(items: dict, lines: list, title: str, commons: str) -> str:
    """The whiteboard as a page of its own, styled as `commons`, the Commons page's HTML.

    Components
    ----------
    - how: How does a drawing become a page in the style of the other tabs?
    - how_parent: emc2p.entity_graph.whiteboard
    """
    width, height = (max(i[axis] for i in items.values()) + MARGIN + extra for axis, extra in (("x", 15), ("y", 0)))
    drawn = [f'<line x1="{items[a]["x"]}" y1="{items[a]["y"]}" x2="{items[b]["x"]}" y2="{items[b]["y"]}"/>' for a, b in lines]
    boxes = []
    for item in items.values():
        at = f'style="left:{item["x"]}px;top:{item["y"]}px"'
        if "group_label" in item:
            boxes.append(f'<div class="at group" {at}>{escape(item["group_label"][0][0])}</div>')
            continue
        status = item.get("box_status", [])
        tone = f' data-tone="{status[0][1]}"' if status else ""
        text = "".join(f"<p>{escape(line)}</p>" for line, _ in item.get("box_line", []))
        text += "".join(f'<p class="status">{escape(words)}</p>' for words, _ in status)
        boxes.append(f'<div class="at box"{tone} {at}><b>{escape(item["box_title"][0][0])}</b>{text}</div>')
    styles = re.search(r"<style>.*?</style>", commons, re.S)[0]
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(title)}</title>
{styles}
{STYLE}</head><body>
<header><div class="wrap"><h1>Whiteboard</h1><a class="home" href="index.html">‹ Back to Commons</a></div></header>
<main class="scroll" tabindex="0" aria-label="Whiteboard"><div class="board" style="width:{width}px;height:{height}px">
<svg width="{width}" height="{height}" aria-hidden="true">{"".join(drawn)}</svg>
{chr(10).join(boxes)}
</div></main></body></html>
"""
