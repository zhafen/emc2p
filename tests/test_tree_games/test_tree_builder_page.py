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

from .test_review_builder import _review, make_repo
from .test_tree_data import APOLLO

PAGE = games.TREE_TEMPLATE
COMMONS = Path(games.__file__).parents[1] / "entity_graph" / "how_tree.html"

# An element that takes whatever the script does to it, and a browser's storage. Nothing is drawn.
STUBS = r"""
const fs = require("fs"), store = JSON.parse(process.argv[3]);
const el = new Proxy(function () {}, { get: (t, k) => k === Symbol.toPrimitive ? () => "" : k === Symbol.iterator ? function* () {} : k === "matches" ? false : el, set: () => true, apply: () => el });
const document = { getElementById: id => id === "data" ? { textContent: fs.readFileSync(process.argv[2], "utf8") } : el, querySelector: () => null, querySelectorAll: () => [], addEventListener() {}, body: el, documentElement: el };
const localStorage = { getItem: k => store[k] ?? null, setItem: (k, v) => { store[k] = v; } };
let innerWidth = 1000; const matchMedia = () => el, addEventListener = () => {}, getComputedStyle = () => el, innerHeight = 800, window = {}, CSS = { escape: x => x };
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
    (tmp_path / "page.js").write_text(f"globalThis.LLW = require({json.dumps(str(games.DRAWING))});\n" + STUBS + script + "\nrender = setZone; renderBar = renderBms = scrollToNode = () => {};\npickRepo(saved.repo);\n"
                                      f"const result = (() => {{ {moves} }})();\nconsole.log(JSON.stringify({{ result, saved: store }}));")
    kept = {key: json.dumps(value) for key, value in (saved or {}).items()}
    run = subprocess.run(["node", str(tmp_path / "page.js"), str(tmp_path / "data.json"), json.dumps(kept)], capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    out = json.loads(run.stdout)
    return dict(result=out["result"], saved={key: json.loads(value) for key, value in out["saved"].items()})


def _named_data() -> dict:
    # an idea, and under it a package with a question, a file without one, a method and a module that stands for another file
    py = lambda path, name, kind="module", symbol="", **more: dict(_node(name, **more), kind=kind, question=None, location=f"demo/{path}" + (f"::{symbol}" if symbol else ""),
                                                                   path=f"demo/{path}:demo.{path.removesuffix('.py').replace('/', '.')}" + (f".{symbol}" if symbol else ""))
    nodes = {"root": _node("how graph", ["mission"]), "mission": _node("demo_mission", ["an_idea"]), "an_idea": _node("an_idea", ["pack", "plain", "fn", "page"]),
             "pack": py("pkg/__init__.py", "__init__") | dict(question="Why a package?"), "plain": py("pkg/plain.py", "plain"),
             "fn": py("pkg/plain.py", "go", "function", "Box.go") | dict(question="A way to go?"),
             "page": py("pkg/page.py", "page", "file") | dict(question="Zebra page?", location="demo/pkg/page.html")}
    nodes["root"]["path"] = None
    return games.build_tree_data({"root": "root", "nodes": nodes}, [Path("demo")])


def test_the_name_is_the_title_and_the_question_stands_under_it(tmp_path):
    ids = '["an_idea", "pack", "plain", "fn", "page"]'
    shown, kept, pile, tip = play(tmp_path, f"""const say = () => {ids}.map(x => [label(x).title, label(x).sub]), pile = sortedPile().map(x => x.l.title);
        const shown = say(), tip = told(label("pack")), none = subHtml(label("plain")); opts.hideNames = true; st.sorted = null;
        return [shown, say(), [pile, sortedPile().map(x => x.l.title)], [tip, none, told(label("fn"))]];""", _named_data())["result"]
    assert shown == [["an_idea", "How is an_idea done?"], ["pkg/", "Why a package?"], ["plain.py", ""], ["Box.go", "A way to go?"], ["page.py", "Zebra page?"]]
    # hidden, the question is the title and no name of an entity is left
    assert kept == [["How is an_idea done?", ""], ["Why a package?", ""], ["demo/pkg/plain.py", ""], ["A way to go?", ""], ["Zebra page?", ""]]
    assert pile == [["Box.go", "page.py", "pkg/", "plain.py"], ["A way to go?", "demo/pkg/plain.py", "Why a package?", "Zebra page?"]]
    assert tip == ["pkg/: Why a package?", "", "A way to go?"]


def test_a_players_wording_takes_the_place_of_the_question_and_not_of_the_name(tmp_path):
    out = play(tmp_path, """editing = "an_idea"; commitEdit("My words?"); const l = label("an_idea"), row = rowHtml("an_idea", completeMap(st), 1);
        attach("an_idea"); held = "plain"; attach("mission"); putHere(); held = "pack"; attach("mission"); putHere(); held = "fn"; attach("an_idea"); doMove(st, "fn", "pack");
        const text = exportText(allChanges(), []); save(); editing = "an_idea"; commitEdit(""); return { l, row, text, back: label("an_idea") };""", _named_data())
    l, row = out["result"]["l"], out["result"]["row"]
    assert (l["title"], l["sub"], l["orig"], l["mine"]) == ("an_idea", "My words?", "How is an_idea done?", True)
    assert '<span class="t code">an_<wbr>idea</span><span class="sb">My words?</span>' in row and "Your wording" in row
    assert (out["result"]["back"]["sub"], out["result"]["back"]["mine"]) == ("How is an_idea done?", False)
    assert "— move: from an_idea to demo/pkg/\n" in out["result"]["text"]  # a file by its path, since many packages have an __init__.py
    assert 'reword: "How is an_idea done?" → "My words?"' in out["result"]["text"]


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


def wide_tree() -> dict:
    """A mission with two branches of three each, and three on each of those: 27 branches, of which one is loose."""
    nodes = {"root": _node("how graph", ["mission"]), "mission": _node("demo_mission", ["ash", "bay"])}
    for one in ("ash", "bay"):
        nodes[one] = _node(one, [one + n for n in "123"])
        for two in "123":
            nodes[one + two] = _node(one + two, [one + two + n for n in "xyz"])
            nodes.update({one + two + n: _node(one + two + n) for n in "xyz"})
    nodes["root"]["path"] = None
    data = games.build_tree_data({"root": "root", "nodes": nodes}, [Path("demo")])
    view = data["repos"][0]
    view["stands"] = [b for b in view["branches"] if b not in ("ash", "bay", "ash2x")]
    return data


def test_the_zoom_leaves_the_branches_within_the_steps_and_the_path_to_them(tmp_path):
    out = play(tmp_path, """held = "ash2x"; const by = {}; for (const k of NEAR) { opts.near = k; setZone(); by[k] = Z && [[...Z.set].sort(), [...Z.see].filter(x => !Z.set.has(x))]; }
        const f = nearSizes(held); return { by, n: f.n, all: f.all, first: nearNext(f, null) };""", wide_tree())
    got = out["result"]
    # From ash2: itself, y and z below it, ash above, then ash1, ash3 and the mission; with a third step bay and what ash1 and ash3 carry.
    assert got["by"]["2"] == [["ash", "ash1", "ash2", "ash2y", "ash2z", "ash3", "mission"], []]
    assert len(got["by"]["3"][0]) == 14 == got["n"]["3"] and "bay" in got["by"]["3"][0] and "bay1" not in got["by"]["3"][0]
    assert got["all"] == 26 and got["by"]["5"] is None  # five steps reach the whole tree, which is no zoom
    assert got["first"] == 2 and got["n"]["4"] == 17  # the first press leaves at most half of the tree


def test_the_zoom_never_leaves_only_one_or_two_branches(tmp_path):
    chain = {"root": _node("how graph", ["mission"]), "mission": _node("demo_mission", ["n0"])}
    chain |= {f"n{i}": _node(f"n{i}", [f"n{i + 1}"] if i < 9 else []) for i in range(10)}
    chain["root"]["path"] = None
    data = games.build_tree_data({"root": "root", "nodes": chain}, [Path("demo")])
    data["repos"][0]["stands"] = [f"n{i}" for i in range(1, 9)]
    out = play(tmp_path, """held = "n9"; const f = nearSizes(held); f.n[2] = 2; opts.near = 2; setZone(); return [Z.k, Z.set.size, nearNext(f, 3)];""", data)
    assert out["result"] == [3, 4, None]  # the next larger step, and nothing closer on offer


def test_the_zoom_waits_while_the_parent_is_in_the_pile(tmp_path):
    out = play(tmp_path, """opts.near = 2; held = "leaf_a"; setZone(); const none = Z; opts.near = 0; zoomIn(); return [none, opts.near, message.text];""")
    assert out["result"][:2] == [None, 0] and "still in the pile" in out["result"][2] and "deep" not in out["result"][2]


def test_the_zoom_marks_no_row_as_the_right_one(tmp_path):
    # Two branches in the zoom, the right parent among them, are written alike but for their own names.
    out = play(tmp_path, """held = "ash2x"; opts.near = 3; setZone(); const done = completeMap(st); done.set("ash2", true).set("ash1", true); st.kidsOf("ash2").splice(0, 1);
        return { right: rowHtml("ash2", done, 2).replaceAll("ash2", "NAME"), wrong: rowHtml("ash1", done, 2).replaceAll("ash1", "NAME").replace("3 · whole", "2 · whole"), slim: rowHtml("bay1", done, 2), text: nearText() };""", wide_tree())
    got = out["result"]
    assert got["right"] == got["wrong"] and got["text"] == "Within 3 steps: 14 branches"
    assert "slim" in got["slim"] and "<button" not in got["slim"]  # what is outside can't be pressed


def deep_tree(levels=13) -> dict:
    """One branch below another, ``n1`` to ``n13``, and beside each a twig ``t2`` to ``t13``; all of it stands."""
    nodes = {"root": _node("how graph", ["mission"]), "mission": _node("demo_mission", ["n1"])}
    nodes |= {f"n{i}": _node(f"n{i}", [f"n{i + 1}", f"t{i + 1}"] if i < levels else []) for i in range(1, levels + 1)}
    nodes |= {f"t{i}": _node(f"t{i}") for i in range(2, levels + 1)}
    nodes["root"]["path"] = None
    data = games.build_tree_data({"root": "root", "nodes": nodes}, [Path("demo")])
    data["repos"][0]["stands"] = [i for i in nodes if i[0] in "nt" and i != "n1" and i[1:].isdigit()]
    return data


def test_every_level_steps_in_from_the_one_before():
    style = PAGE.read_text().partition("<style>")[2].partition("</style>")[0]
    rules = re.findall(r"^\s*(\.tree ul[^{,]*?) \{([^}]*)\}", style, re.M)
    assert {name for name, _ in rules} == {".tree ul", ".tree ul ul", ".tree ul.far", ".tree ul.flat"}  # no level has a rule of its own, so level 13 steps in as level 2 does
    steps = {name: [int(px) for px in re.findall(r"padding-left: (\d+)", " ".join(body for other, body in rules if other == name))] for name, _ in rules}
    assert len(steps[".tree ul"]) == 3 and min(steps[".tree ul"] + steps[".tree ul.far"]) >= 3 and steps[".tree ul ul"] == []
    assert steps[".tree ul.flat"] == [0]  # only the way there, whose slim rows step in on their own
    assert ".way > .line { margin-left: calc(var(--d) * 5px); }" in style


def test_the_rows_start_nearer_to_a_deep_branch(tmp_path):
    out = play(tmp_path, """const path = Array.from({ length: 14 }, (_, i) => i), ask = (end, now, most) => baseFor(path.slice(0, end + 1), now, most);
        return { near: ask(5, 0, 5), far: ask(6, 0, 5), stays: ask(8, 4, 5), on: ask(10, 4, 5), back: ask(3, 7, 5), other: baseFor([0, 20, 21], 4, 5), wide: ask(13, 0, 11), all: path.map(end => end - ask(end, 0, 5)) };""")
    got = out["result"]
    assert got["near"] == 0 and got["far"] == 4 and got["stays"] == 4 and got["on"] == 8 and got["wide"] == 8
    assert got["back"] == 0 and got["other"] == 0  # a branch that is not further out from there: the mission is near enough
    assert max(got["all"]) <= 5


def test_the_rows_follow_what_is_opened_gone_to_or_picked_up_and_nothing_is_stored(tmp_path):
    out = play(tmp_path, """save(); const kept = JSON.stringify(store), all = [], step = () => { setZone(); setBase(); look = null; all.push([base, way.size]); };
        openAll(); step(); held = "n9"; step(); held = null; look = "n4"; step(); look = "n8"; step(); look = "n9"; step(); startMove("n12"); step(); moving = null; startAt("n3"); step(); startAt(st.id); step(); innerWidth = 1280; look = "n13"; step();
        return { all, same: kept === JSON.stringify(store) };""", deep_tree())
    assert out["result"]["all"] == [[None, 0]] * 4 + [["n5", 5], ["n5", 5], ["n3", 3], [None, 0], [None, 0]]  # a wide window has room for all 13
    assert out["result"]["same"]


def test_the_way_there_can_be_pressed_and_says_its_true_level(tmp_path):
    out = play(tmp_path, """openAll(); base = "n9"; setBase(); const done = completeMap(st), row = (x, d) => rowHtml(x, done, d), seen = [...way.keys()]; held = "x"; const up = row("n4", 4), base9 = row("n9", 9), root = row(st.id, 0);
        moving = "n3"; const bad = row("n4", 4), good = row("n2", 2); return { seen, up, base9, root, bad, good };""", deep_tree())
    got = out["result"]
    assert got["seen"] == ["mission", *(f"n{i}" for i in range(1, 9))]
    assert 'data-at="n4"' in got["up"] and 'data-base="n4"' in got["up"] and "level 4" in got["up"] and "--d:4" in got["up"] and "+1</span>" in got["up"]
    assert "slim" not in got["base9"] and "level 9" in got["base9"] and "whole tree" in got["root"]
    assert 'aria-disabled="true"' in got["bad"] and "aria-disabled" not in got["good"]


def test_the_chosen_zoom_is_kept_with_the_settings_and_starts_off(tmp_path):
    first = play(tmp_path, """const before = opts.near; held = "ash2x"; zoomIn(); return [before, opts.near];""", wide_tree())
    assert first["result"] == [None, 2] or first["result"] == [0, 2]
    kept = first["saved"]["tree-games.settings.v1"]
    assert kept["near"] == 2
    again = play(tmp_path, """held = "ash2x"; setZone(); const on = Z.k; attach("bay1"); const outside = ask; attach("ash1"); const inside = ask.at; zoomOut(); return [on, outside, inside, Z];""",
                 wide_tree(), {"tree-games.settings.v1": kept | {"trunkLow": False}})
    assert again["result"] == [2, None, "ash1", None]
    assert again["saved"]["tree-games.settings.v1"] == {"shuffle": False, "hideNames": False, "mathHints": False, "trunkLow": False, "near": 0}


def test_the_trunk_is_at_the_top_unless_chosen_otherwise(tmp_path):
    for saved, low in (({}, False), ({"trunkDown": True}, False), ({"trunkLow": True}, True)):  # trunkDown was saved without being chosen
        out = play(tmp_path, "return [opts.trunkLow, hintKey()];", wide_tree(), {"tree-games.settings.v1": saved})
        other = play(tmp_path, f"opts.trunkLow = {str(not low).lower()}; return hintKey();", wide_tree())
        assert out["result"][0] is low and out["result"][1] != other["result"]


def city_data() -> dict:
    """One branch with a file of a class, its two methods, a function in a function and a file below that; another branch with a folder and a lone function."""
    def code(name, kind, *children, file="demo/pkg/a.py"):
        return _node(name, children) | dict(kind=kind, location=file if kind in ("module", "file") else f"{file}::{name}")
    nodes = {"root": _node("how graph", ["mission"]), "mission": _node("demo_mission", ["work", "pages"]),
             "work": _node("work", ["a"]), "pages": _node("pages", ["folder", "alone"]),
             "a": code("a", "module", "Box", "run"), "Box": code("Box", "class", "Box.open", "Box.shut"),
             "Box.open": code("Box.open", "function"), "Box.shut": code("Box.shut", "function"),
             "run": code("run", "function", "step"), "step": code("step", "function", "b"),
             "b": code("b", "module", file="demo/lib/b.py"), "alone": code("alone", "function"),
             "folder": code("folder", "file", "text", file="demo/docs"), "text": code("text", "file", file="demo/docs/x.md")}
    nodes["root"]["path"] = None
    data = games.build_tree_data({"root": "root", "nodes": nodes}, [Path("demo")])
    data["nodes"]["folder"]["s"] = 1
    return data


def test_the_city_draws_the_same_tree_with_files_as_buildings(tmp_path):
    out = play(tmp_path, """opts.view = "city"; const L = cityScene(st).L;
        return { floors: L.buildings.map(b => [b.id, b.parent, [...new Set(b.windows.map(w => w.top))].map(y => b.windows.filter(w => w.top === y).map(w => w.id))]), limbs: L.limbs.map(l => l.id).sort(),
            all: [...st.pieces].sort(), hoods: [...cityScene(st).hoods.keys()] };""", city_data())
    got = out["result"]
    floors = {i: (parent, rows) for i, parent, rows in got["floors"]}
    assert floors == {"a": ("^a", [["Box", "Box.open", "Box.shut"], ["run"], ["step"]]), "b": ("^a", []), "alone": ("pages", []), "text": ("folder", [])}
    assert got["limbs"] == ["^a", "folder", "mission", "pages", "work"]  # a folder and a branch without a file stay branches
    drawn = {*floors, *(i for _, rows in floors.values() for row in rows for i in row), *got["limbs"]} - {"^a", "mission"}
    assert sorted(drawn) == got["all"]  # every branch is drawn, once
    assert set(got["hoods"]) == {"pkg", "lib", "docs"}


def test_a_building_takes_the_outline_in_the_data_and_does_without(tmp_path):
    data = city_data()
    ask = """return cityScene(st).L.buildings.map(b => [b.id, b.steps.length, b.door.x - b.x + b.w / 2]);"""
    plain = {i: steps for i, steps, _ in play(tmp_path, ask, data)["result"]}
    shaped = next(iter(plain))
    data["nodes"][shaped]["o"] = [80, 30, 90, 10, 60, 20]
    out = play(tmp_path, ask, data)["result"]
    assert set(plain.values()) == {3} and {i: steps for i, steps, _ in out} == plain | {shaped: 5}
    assert len({round(inset, 1) for *_, inset in out}) == 1


def test_only_what_is_grown_shows_in_the_city(tmp_path):
    out = play(tmp_path, """opts.view = "city"; const see = () => [...standingWithGhosts(st)].sort(), one = see(); hang("a", "work"); hang("Box", "a");
        const two = see(), svg = LLW.render(cityScene(st).L, { visible: standingWithGhosts(st), label: x => label(bare(x)).title }); return { one, two, svg };""", city_data())
    got = out["result"]
    assert got["one"] == ["mission", "pages", "work"] and got["two"] == ["Box", "^a", "a", "mission", "pages", "work"]
    assert re.findall(r'data-id="([^"]+)"', got["svg"].partition("llw-building")[2]) == ["a", "Box"]  # one window has light
    assert "How is run done" not in got["svg"] and "How is b done" not in got["svg"]


def test_switching_between_tree_and_city_changes_nothing_else(tmp_path):
    out = play(tmp_path, """hang("a", "work"); bmToggle("run"); saved.f.demo = { [fkey("a")]: { n: "why" } }; mark = "a"; held = "run"; opts.near = 3; setZone(); save();
        globalThis.scrollY = 40; const went = []; globalThis.scrollTo = (x, y) => went.push(y); renderScene = mountPortrait = middle = fit = () => {};
        const all = () => JSON.stringify([saved, [...st.at], held, moving, mark, focus, zoom, [...open], message, Z && [Z.key, [...Z.set]], store["tree-builder.v1"], scrollY]);
        const before = all(), kept = { ...readOpts() }; setView("city"); const city = all(), then = { ...readOpts() }; setView("tree"); return { same: before === city && city === all(), kept, then, back: readOpts(), went };""", city_data())
    got = out["result"]
    assert got["same"] and got["went"] == []
    assert got["then"] == got["kept"] | got["then"] and got["then"]["view"] == "city" and got["back"]["view"] == "tree"


def test_the_view_starts_as_a_tree_and_is_kept_with_the_settings(tmp_path):
    ask = 'return [isCity(), Object.keys(opts).includes("view")];'
    assert play(tmp_path, ask)["result"] == [False, False]
    assert play(tmp_path, ask, saved={"tree-games.settings.v1": {"view": "city"}})["result"] == [True, True]
    assert play(tmp_path, ask, saved={"tree-games.settings.v1": {"view": 7}})["result"] == [False, False]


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


# The changes of a review: x grows where the tree has it, once its own parent stands.
GROW_ALL = "const grow = x => { const p = st.par.get(x)[0]; if (!onTree(p)) grow(p); if (!onTree(x)) { held = x; attach(p); } };"


def test_the_changes_of_a_review_can_be_read_again_once_they_are_placed(tmp_path):
    out = play(tmp_path, GROW_ALL + """const all = sortedPile().map(x => x.id), first = all.find(x => onTree(st.par.get(x)[0]) && st.T.has(x)), before = [lists(), placed().map(x => x.id).filter(x => st.T.has(x))];
        grow(first); save(); const kept = JSON.stringify(store);
        const some = [lists(), placed().map(x => x.id).filter(x => st.T.has(x))]; listing = true;
        const html = placedHtml([]), told = all.filter(x => !onTree(x)).filter(x => html.includes(`rd:${esc(x)}"`) || html.includes(esc(label(x).title) + '<'));
        readChange(first); const card = readHtml(first).h; save();
        const same = kept === JSON.stringify(store); readList(); all.filter(x => !onTree(x)).forEach(grow); listing = false;
        const list = placed().map(x => x.id); readChange(list[0]); const walk = [read]; for (const x of list) { readStep(1); walk.push(read); }
        readStep(-1); walk.push(read);
        return { before, first, some, told, card, same, all, list, walk, over: lists(), left: left(st), gone: placedHtml([]).match(/data-gonego/g).length };""", _review(make_repo(tmp_path)))["result"]
    first, listed = out["first"], out["list"]
    assert out["before"][1] == [] and out["some"] == [False, [first]]
    assert out["told"] == []  # nothing of what is still in the pile
    assert 'data-fk="read"' in out["card"] and "data-at" not in out["card"]
    assert out["same"], "reading a change stores nothing"
    assert out["left"] == 0 and out["over"], "the list takes the place of the empty pile"
    assert sorted(listed) == sorted(out["all"]) and out["walk"] == [*listed, listed[-1], listed[-2]]
    assert out["gone"] == 2


def test_reading_gives_way_to_a_move_and_is_not_there_without_a_review(tmp_path):
    out = play(tmp_path, GROW_ALL + """sortedPile().map(x => x.id).forEach(grow); const id = placed()[0].id; readChange(id); const was = reading(); moving = id;
        const during = [reading(), lists()]; moving = null; return [was === id, during, reading() === id];""", _review(make_repo(tmp_path)))
    assert out["result"] == [True, [None, False], True]
    plain = play(tmp_path, GROW_ALL + "const id = sortedPile()[0].id; grow(id); listing = true; readChange(id); return [placed().length, lists(), reading()];")
    assert plain["result"] == [0, False, None]
