"""What the page of the Tree city builder (emc2p/tree_games/tree_city.html) does with a small city: its script
runs in node, without a browser and without drawing anything. How the page looks is checked by hand in a browser.

Components
----------
- how: How is what happens in a game with buildings and floors checked without a browser?
- how_parent: emc2p_tree_city_builder
"""

import json
import shutil
import subprocess

import pytest

from emc2p.tree_games import build as games

from .test_tree_builder_page import STUBS


def city() -> dict:
    """The page's data: two big branches with two twigs each, and on the four twigs six files, all but one with two floors."""
    node = lambda name, children=(), **more: dict(name=name, kind="concept", question=f"How is {name} done?", description="", children=list(children), repo="demo", **more)
    nodes = dict(trunk=node("trunk", ["east", "west"]), east=node("east", ["e1", "e2"]), west=node("west", ["w1", "w2"]),
                 e1=node("e1", mark=1), e2=node("e2"), w1=node("w1"), w2=node("w2"))
    piece = lambda name, spot, floors=2, **more: dict(
        file=f"demo/{name}.py", repo="demo", lines=20, shape=[9, 4], hash="h", question="", description="", spots=[spot],
        **(dict(floors=[dict(n=f"{name}_{i}", k="function", l=10 - i) for i in range(floors)]) if floors else {}), **more)
    pieces = [piece("a", "e1", streets=["demo/b.py"]), piece("b", "e1"), piece("c", "e2"), piece("d", "w1"), piece("e", "w2"), piece("plain", "w2", 0)]
    return dict(repos=[dict(name="demo", root="trunk", extra=[])], nodes=nodes, pieces=pieces, changed=None)


HELPERS = """
const hold = x => { held = x.includes("::") ? byFloor(x) : byFile(x); setZone(); };
const raise = () => { for (const p of pieces) entry(p).at = p.at[0]; };
"""


def play(tmp_path, moves: str, saved: dict | None = None) -> dict:
    """What the JavaScript in ``moves`` returns after the page's script ran on the city, with what the browser kept."""
    if not shutil.which("node"):
        pytest.skip("node is not installed")
    script = games.TEMPLATE.read_text().rpartition("<script>")[2].partition("</script>")[0]
    script, start, _ = script.rpartition("if (D.repos.length) {")
    assert start
    (tmp_path / "data.json").write_text(json.dumps(city()))
    (tmp_path / "page.js").write_text(STUBS + f"const LLW = require({json.dumps(str(games.DRAWING))});\n" + script + HELPERS +
                                      "\nrender = setZone; scrollToNode = () => {};\npickRepo(saved.repo);\n"
                                      f"const result = (() => {{ {moves} }})();\nconsole.log(JSON.stringify({{ result, saved: store }}));")
    kept = {key: json.dumps(value) for key, value in (saved or {}).items()}
    run = subprocess.run(["node", str(tmp_path / "page.js"), str(tmp_path / "data.json"), json.dumps(kept)], capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    out = json.loads(run.stdout)
    return dict(result=out["result"], saved={key: json.loads(value) for key, value in out["saved"].items()})


KEY = "treehouse-builder.v1"


def test_progress_from_before_the_floors_still_stands(tmp_path):
    before = {KEY: dict(v={"demo/a.py#h": dict(tried=[], at="e1"), "demo/d.py#h": dict(tried=["w2"], at="w2", rec="w1", flag=True, note="why")}, b={"west": {}}, seed={}, repo="demo")}
    out = play(tmp_path, "save(); return [pieces.filter(placed).map(p => p.file), changes().map(lineOf), openFloors().length]", before)
    assert out["result"] == [["demo/a.py", "demo/d.py"], ["demo/d.py — move: from w1 to w2; flagged; note: why", "west — recorded under trunk"], 4]
    assert {k: out["saved"][KEY][k] for k in ("v", "b")} == {k: before[KEY][k] for k in ("v", "b")}


def test_a_floor_is_handed_out_only_once_its_building_stands(tmp_path):
    out = play(tmp_path, """const none = openFloors().length; hold("demo/a.py"); build("e1"); setMode("floors");
                            return [none, tray.map(f => f.id)]""")
    assert out["result"] == [0, ["demo/a.py::a_0", "demo/a.py::a_1"]]


def test_a_floor_goes_into_its_own_building_and_gets_light(tmp_path):
    out = play(tmp_path, """raise(); hold("demo/a.py::a_1"); putFloor("demo/a.py");
                            return [isLit(byFile("demo/a.py"), 1), isLit(byFile("demo/a.py"), 0), inside.file, held, changes().length]""")
    assert out["result"] == [True, False, "demo/a.py", None, 0]
    assert out["saved"][KEY]["r"] == {"demo/a.py::a_1": dict(tried=[], at="demo/a.py")}


def test_another_building_is_a_hint_first_and_a_change_when_the_player_is_sure(tmp_path):
    out = play(tmp_path, """raise(); hold("demo/a.py::a_0"); const said = [];
        for (const f of ["b", "c", "d"]) { putFloor(`demo/${f}.py`); said.push(message.text.split(" If it seems")[0]); }
        const waits = !floorIn(held); putFloor("demo/d.py", true); const lines = changes().map(lineOf);
        undo("move", "f:demo/a.py::a_0"); return [said, waits, lines, changes().length, floorEntry(byFloor("demo/a.py::a_0")).at]""")
    said, waits, lines, after, at = out["result"]
    assert said == ["The code has this floor in another building on this same branch.", "The code has this floor in a building on a neighbouring twig of the same branch.",
                    "The code has this floor in a building on a different big branch."]
    assert waits and lines == ["demo/a.py:a_0 — move: from demo/a.py to demo/d.py"]
    assert after == 0 and at == "demo/a.py"


def test_a_floor_follows_its_building_to_another_branch(tmp_path):
    out = play(tmp_path, """raise(); entry(byFile("demo/a.py")).at = "w1"; hold("demo/a.py::a_0"); const where = spotsOf(held);
                            putFloor("demo/a.py"); return [where, path]""")
    assert out["result"][0] == ["w1"]


def test_the_zoom_counts_places_and_never_leaves_fewer_than_three(tmp_path):
    out = play(tmp_path, """raise(); const all = []; for (const x of ["demo/a.py::a_0", "demo/plain.py"]) { if (!x.includes("::")) delete entry(byFile(x)).at;
          hold(x); for (let i = 0; i < 8; i++) zoomIn(); all.push([Z.k, Z.n, [...Z.set].sort(), path]); zoomOut(); }
        return [all, Z, FEW]""")
    (floor, file), after, few = out["result"]
    assert after is None and few == 3
    assert floor == [3, 3, ["e1", "e2"], ["trunk", "east"]]  # the buildings a, b and c; one step from e1 would leave two
    assert file[1] >= 3 and "w2" in file[2] and "e1" not in file[2]
    assert out["saved"]["tree-games.settings.v1"]["near"] == 0


def test_a_place_out_of_the_zoom_takes_nothing(tmp_path):
    out = play(tmp_path, """raise(); hold("demo/a.py::a_0"); for (let i = 0; i < 8; i++) zoomIn(); putFloor("demo/d.py", true); return !floorIn(byFloor("demo/a.py::a_0"))""")
    assert out["result"] is True


def test_bookmarks_start_from_the_graph_and_only_differences_are_kept(tmp_path):
    out = play(tmp_path, """raise(); const first = bookmarks().map(m => m.key); bmToggle("n:e1"); bmToggle("p:demo/a.py"); bmToggle("n:w1"); bmToggle("n:w1");
                            return [first, bookmarks().map(m => m.key), changes().map(lineOf)]""")
    assert out["result"] == [["n:e1"], ["p:demo/a.py"], ["e1 — bookmark: remove", "demo/a.py — bookmark: add"]]
    assert out["saved"][KEY]["k"] == {"n:e1": 0, "p:demo/a.py": 1}


def test_streets_join_both_ways(tmp_path):
    out = play(tmp_path, """raise(); const j = p => { const { to, by } = joined(byFile(p)); return [to, by].map(x => x.map(q => q.file)); };
                            return [j("demo/a.py"), j("demo/b.py")]""")
    assert out["result"] == [[["demo/b.py"], []], [[], ["demo/a.py"]]]


def test_the_old_address_leads_to_the_page(tmp_path):
    games.forward("tree_city.html", tmp_path / "treehouse.html")
    page = (tmp_path / "treehouse.html").read_text()
    assert 'content="0; url=tree_city.html"' in page and '<a href="tree_city.html">Tree city builder</a>' in page and len(page) < 700
