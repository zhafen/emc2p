"""What the page of the tree builder and the review builder (emc2p/tree_games/tree_builder.html) does with a
small tree: its script runs in node, without a browser and without drawing anything. How the page looks and
plays is checked by hand in a browser.

Components
----------
- how: How are the rules of the tree builder's page checked without a browser?
- how_parent: emc2p_tree_builder
"""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from emc2p.tree_games import build as games

from .test_treehouse_page import APOLLO

PAGE = games.TREE_TEMPLATE
COMMONS = Path(games.__file__).parents[1] / "entity_graph" / "how_tree.html"

# An element that takes whatever the script does to it, and a browser's storage. Nothing is drawn.
STUBS = r"""
const fs = require("fs"), store = JSON.parse(process.argv[3]);
const el = new Proxy(function () {}, { get: (t, k) => k === Symbol.toPrimitive ? () => "" : k === Symbol.iterator ? function* () {} : k === "matches" ? false : el, set: () => true, apply: () => el });
const document = { getElementById: id => id === "data" ? { textContent: fs.readFileSync(process.argv[2], "utf8") } : el, querySelector: () => null, querySelectorAll: () => [], addEventListener() {}, body: el, documentElement: el };
const localStorage = { getItem: k => store[k] ?? null, setItem: (k, v) => { store[k] = v; } };
const matchMedia = () => el, addEventListener = () => {}, getComputedStyle = () => el, innerHeight = 800, window = {}, CSS = { escape: x => x };
"""


def _node(name, children=(), marked=None):
    node = dict(name=name, kind="concept", question=f"How is {name} done?", description=f"About {name}.", location=None,
                children=list(children), path=f"demo/how.yaml:{name}")
    return node if marked is None else node | {"components": {"bookmark": [{"value": marked}]}}


def tree_data() -> dict:
    """A mission with two branches; ``deep`` and its three children on the one, ``other`` on the other. The graph marks ``leaf_b``."""
    nodes = {"root": _node("how graph", ["mission"]), "mission": _node("demo_mission", ["left", "right"]),
             "left": _node("left", ["deep"]), "right": _node("right", ["other"]), "other": _node("other"),
             "deep": _node("deep", ["leaf_a", "leaf_b", "leaf_c"]), "leaf_a": _node("leaf_a"),
             "leaf_b": _node("leaf_b", marked="No answer yet"), "leaf_c": _node("leaf_c")}
    nodes["root"]["path"] = None
    return games.build_tree_data({"root": "root", "nodes": nodes}, [Path("demo")])


def play(tmp_path, moves: str, data: dict | None = None, saved: dict | None = None) -> dict:
    """What the JavaScript expression ``moves`` gives after the page's script ran on the data, with what the browser kept."""
    if not shutil.which("node"):
        pytest.skip("node is not installed")
    script = PAGE.read_text().rpartition("<script>")[2].partition("</script>")[0]
    script, start, _ = script.rpartition("if (D.repos.length) {")
    assert start
    (tmp_path / "data.json").write_text(json.dumps(data or tree_data()))
    (tmp_path / "page.js").write_text(STUBS + script + "\nrender = renderBar = renderBms = scrollToNode = () => {};\npickRepo(saved.repo);\n"
                                      f"const result = (() => {{ {moves} }})();\nconsole.log(JSON.stringify({{ result, saved: store }}));")
    kept = {key: json.dumps(value) for key, value in (saved or {}).items()}
    run = subprocess.run(["node", str(tmp_path / "page.js"), str(tmp_path / "data.json"), json.dumps(kept)], capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    out = json.loads(run.stdout)
    return dict(result=out["result"], saved={key: json.loads(value) for key, value in out["saved"].items()})


def test_a_bookmark_component_reaches_the_page_and_changes_no_mark():
    nodes = tree_data()["nodes"]
    assert nodes["leaf_b"]["b"] == "No answer yet" and "b" not in nodes["leaf_a"]
    parents, plain, empty = ["deep"], _node("leaf_b"), _node("leaf_b", marked="")
    assert games.tree_node(empty, parents, {}, {})["b"] == ""  # a bookmark without words is one all the same
    assert games.tree_node(plain, parents, {}, {})["h"] == nodes["leaf_b"]["h"]  # so no progress is lost over it


def test_bookmarks_start_as_the_graph_has_them_and_only_differences_are_kept(tmp_path):
    out = play(tmp_path, """const given = bmAll(); bmToggle("leaf_a"); bmToggle("leaf_b"); bmToggle("deep"); bmToggle("deep"); save();
        return { given, now: bmAll(), text: exportText(allChanges(), []) };""")
    assert out["result"]["given"] == ["leaf_b"] and out["result"]["now"] == ["leaf_a"]
    assert out["saved"]["tree-builder.v1"]["b"] == {"demo": {"leaf_a": {"on": 1, "n": "leaf_a"}, "leaf_b": {"on": 0, "n": "leaf_b"}}}
    assert out["result"]["text"].strip().splitlines()[-2:] == ["demo/how.yaml:leaf_a — bookmark: add", "demo/how.yaml:leaf_b — bookmark: remove"]


def test_progress_saved_before_there_were_bookmarks_holds(tmp_path):
    nodes = tree_data()["nodes"]
    before = dict(v={"demo": {f"deep#{nodes['deep']['h']}": {"a": "left"}}}, repo="demo", limb={}, focus={}, m={}, e={}, seed={}, x={}, d=None,
                  f={"demo": {f"left#{nodes['left']['h']}": {"n": "why"}}}, w={})
    out = play(tmp_path, "save(); return [onTree('deep'), flagOf(st, 'left').n, bmAll()];", saved={"tree-builder.v1": before})
    assert out["result"] == [True, "why", ["leaf_b"]]
    after = out["saved"]["tree-builder.v1"]
    assert {key: after[key] for key in ("v", "f", "repo")} == {key: before[key] for key in ("v", "f", "repo")} and "b" not in after


def test_a_bookmark_follows_its_branch_to_a_new_id_by_name(tmp_path):
    before = dict(v={}, w={}, b={"demo": {"old id": {"on": 1, "n": "other"}, "gone id": {"on": 1, "n": "nowhere"}}})
    out = play(tmp_path, "return [bmAll().sort(), bmList().at(-1)];", saved={"tree-builder.v1": before})
    assert out["result"] == [["gone id", "leaf_b", "other"], "gone id"]


def test_choosing_a_bookmark_goes_to_the_row_or_picks_it_up_from_the_pile(tmp_path):
    out = play(tmp_path, """bmGo("leaf_b"); const pile = [held, message.text]; bmGo("left"); return { pile, row: [mark, open.has(st.id)], held };""")
    held, said = out["result"]["pile"]
    assert held == "leaf_b" and "Still in the pile" in said and "deep" not in said  # nothing on where it grows
    assert out["result"]["row"] == ["left", True] and out["result"]["held"] == "leaf_b"  # what is held stays held


def test_the_list_of_bookmarks_says_nothing_of_where_a_loose_branch_grows(tmp_path):
    out = play(tmp_path, """bmToggle("other"); bmToggle("right"); return bmList();""")
    assert out["result"] == ["right", "leaf_b", "other"]  # the tree first, then the pile by its words


def test_a_bookmark_looks_and_reads_as_on_the_commons_page():
    page, commons = PAGE.read_text(), COMMONS.read_text()
    icon = re.search(r"const BMI = '<svg[^>]*>(.*?)</svg>'", commons)[1]
    assert icon in page
    for words in ("Remove bookmark", "No bookmarks yet. Use the bookmark icon on any", "no longer on the page", "isn’t keeping bookmarks", "<span>Bookmarks</span>"):
        assert words.replace("<span>", "").replace("</span>", "") in commons and words in page


def test_five_small_buttons_take_no_more_width_than_four_did():
    page = PAGE.read_text()
    basis = [int(n) for n in re.findall(r"^\.rb \{ flex: 0 0 (\d+)px|^ *(?:@media[^\n]*coarse\) \{ )\.rb \{ flex-basis: (\d+)px", page, re.M) for n in n if n]
    assert len(basis) == 2 and all(24 <= n and 5 * n <= 4 * 44 for n in basis)


def test_every_colour_is_of_the_apollo_palette():
    page = PAGE.read_text()
    assert {h.lower() for h in re.findall(r"#([0-9a-fA-F]{6}|[0-9a-fA-F]{3})\b", page)} <= APOLLO
