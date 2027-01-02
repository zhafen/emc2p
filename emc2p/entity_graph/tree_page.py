"""The drill-down page: one or several trees in a self-contained HTML viewer, with the assets that the page inlines.

Components
----------
- how: How does browsable hierarchy data become a self-contained file for any browser?
- how_parent: emc2p_drilldown_trees
"""

from __future__ import annotations

import base64
import json
import re
from pathlib import Path

from .common import DATA_PLACEHOLDER
from .component_styles import styled_tree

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


def render_tree_html(tree: dict, title: str = "Tree") -> str:
    """Embed a tree (from `registry_to_tree` or `registry_to_how_tree`) into the drill-down viewer, returning standalone HTML.

    `tree` may instead be ``{"views": [{"label", "tree"}, ...]}``, as
    `render_trees_html` builds, for several trees behind a view switch.
    A tree's ``styles`` list adds rules for how its components look, and
    its ``rules`` say what it emphasises and filters (see `component_styles`).

    Components
    ----------
    - how: How is any entity hierarchy viewed in a browser?
    - how_parent: entity_graph.tree_page
    """
    tree = {**tree, "views": [{**v, "tree": styled_tree(v["tree"])} for v in tree["views"]]} if "views" in tree \
        else styled_tree(tree)
    data = json.dumps(tree, default=str, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")  # "<!--" with "<script" in the data would swallow the page's own script
    html = HOW_TREE_TEMPLATE_PATH.read_text().replace(MATH_PLACEHOLDER, math_assets_html() if has_math(tree) else "", 1)
    html = html.replace(DATA_VIEWER_PLACEHOLDER, data_viewer_js(), 1).replace(DATA_PLACEHOLDER, data)
    return html.replace("<title>How Chain</title>", f"<title>{title}</title>")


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
