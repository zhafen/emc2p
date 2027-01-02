"""Tests for the tree builder's start with every idea standing and whole files to place (emc2p/tree_games/city.py):
what the awkward parts of a how tree become, and that page and command line play this start by the same rules.

Components
----------
- how: How is a start with whole files as pieces checked?
- how_parent: emc2p.tree_games.city.build_city_data
"""

import json
from pathlib import Path

import pytest

from emc2p.tree_games import build as games
from emc2p.tree_games import city, follow
from emc2p.tree_games import moves as tools

from .test_moves import PAGE_MOVE
from .test_tree_builder_page import play

FILES = {
    "pkg/__init__.py": "",
    "pkg/core.py": "def first():\n    pass\n\n\nclass Box:\n    def open(self):\n        pass\n\n    def shut(self):\n        pass\n\n\ndef last():\n    pass\n",
    "pkg/helpers.py": "def aid():\n    pass\n",
    "pkg/lonely.py": "x = 1\n",
    "pkg/loose.py": "def drift():\n    pass\n",
    "pkg/page.html": "<p>\n</p>\n",
    "conf/a.yaml": "a: 1\n",
    "tests/test_core.py": "def test_first():\n    pass\n",
}


def _idea(name, *children):
    return dict(name=name, kind="concept", question=f"How is {name} done?", description=f"About {name}.", location=None, path=f"demo/how.yaml:{name}", children=list(children))


def _code(file, symbol="", *children, kind=None, question=None, location=None):
    module = f"demo/{file}".removesuffix(".py").replace("/", ".")
    return dict(name=symbol.rpartition(".")[2] or Path(file).stem, kind=kind or ("function" if symbol else "module"), question=question, description=None,
                location=location or f"demo/{file}" + (f"::{symbol}" if symbol else ""), path=f"demo/{file}:{module}" + (f".{symbol}" if symbol else ""), children=list(children))


def _how() -> dict:
    """Every awkward case at once: see the comments."""
    nodes = {
        "root": _idea("how graph", "mission"),
        "mission": _idea("demo_mission", "engine", "checks", "readme"),
        "readme": dict(_idea("demo_readme"), kind="file", location="pkg/page.html"),  # a file right on the mission, its location without the repository
        "engine": _idea("demo_engine", "core", "aid", "init", "drift"),  # ``aid`` and ``drift`` are code of files that are elsewhere, or not in the graph
        "checks": _idea("demo_checks", "conf"),
        "core": _code("pkg/core.py", "", "first", "inner", "helpers"),  # a file on a file
        "inner": _idea("demo_inner", "Box"),  # an idea on a file, which has code of the file on it
        "Box": _code("pkg/core.py", "Box", "deeper", "shut", kind="class"),
        "deeper": _idea("demo_deeper", "open"),  # an idea on code
        "open": _code("pkg/core.py", "Box.open"),
        "shut": _code("pkg/core.py", "Box.shut"),
        "first": _code("pkg/core.py", "first", "test_core", question="How does it start?"),  # a test on a function
        "last": _code("pkg/core.py", "last"),
        "helpers": _code("pkg/helpers.py", kind="file", location="conf/a.yaml"),  # a module that names another file with ``source_file``
        "aid": _code("pkg/helpers.py", "aid", "last"),
        "init": _code("pkg/__init__.py"),
        "drift": _code("pkg/loose.py", "drift"),
        "conf": dict(_idea("demo_conf"), kind="file", location="conf"),  # a folder
        "test_core": _code("tests/test_core.py", "", "test_first"),
        "test_first": _code("tests/test_core.py", "test_first"),
        "lonely": _code("pkg/lonely.py"),  # without a parent
        "ring_a": _idea("demo_ring_a", "ring_b"), "ring_b": _idea("demo_ring_b", "ring_a"),  # ideas that hold up only each other
    }
    nodes["root"]["path"] = None
    return dict(root="root", nodes=nodes)


@pytest.fixture
def data(tmp_path):
    for name, text in FILES.items():
        path = tmp_path / "demo" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return city.build_city_data(_how(), [tmp_path / "demo"])


def _on(data):
    return {c: [p for p, n in data["nodes"].items() if c in n["c"]] for c in data["nodes"]}


def test_every_file_goes_on_an_idea_and_every_idea_stands(data):
    on, nodes, view = _on(data), data["nodes"], data["repos"][0]
    path = {data["files"][nodes[b]["f"]].removeprefix("demo/"): on[b] for b in view["branches"] if nodes[b]["k"] in ("module", "file")}
    assert path == {"pkg/__init__.py": ["engine"], "pkg/core.py": ["engine"], "pkg/helpers.py": ["engine"], "pkg/loose.py": ["engine"],
                    "pkg/lonely.py": ["mission"], "pkg/page.html": ["mission"], "conf": ["checks"], "tests/test_core.py": ["engine"]}
    ideas = {i for i, n in nodes.items() if n["k"] == "concept"}
    assert ideas == {"mission", "engine", "checks", "inner", "deeper", "ring_a", "ring_b"}
    assert on["inner"] == ["engine"] and on["deeper"] == ["inner"] and on["ring_a"] == ["mission", "ring_b"]
    assert ideas - {"mission"} == ideas & {*view["first"], *view["stands"]} and view["first"] == ["engine", "checks", "ring_a"]


def test_a_building_is_whole_and_its_floors_are_in_the_order_of_the_file(data):
    nodes = data["nodes"]
    assert nodes["core"]["c"] == ["first", "Box", "last"] and nodes["Box"]["c"] == ["open", "shut"] and nodes["helpers"]["c"] == ["aid"]
    assert nodes["helpers"]["k"] == "module" and nodes["first"]["c"] == []
    assert nodes["core"]["o"][0] == 14 and "o" not in nodes["conf"]


def test_code_files_come_before_other_files_and_tests_last(data, tmp_path):
    nodes, todo = data["nodes"], []
    progress = tmp_path / "game.json"
    for _ in range(8):
        piece = tools.next_piece(data, progress)["piece"]
        todo.append(piece["name"])
        with tools.opened(data, progress) as game:
            at = tools.handle(game, game.parents[game.saved["held"]][0])
        counts = tools.place(data, progress, at)["counts"]
    assert todo == ["pkg/__init__.py", "pkg/core.py", "pkg/helpers.py", "pkg/lonely.py", "pkg/loose.py", "conf", "pkg/page.html", "tests/test_core.py"]
    assert [b for b in nodes if "t" in nodes[b]] == ["test_core"] and counts["parts"] == [("code files", 7, 7), ("test files", 1, 1)]
    assert tools.next_piece(data, progress) == dict(note="Every building is placed.")


@pytest.mark.parametrize("path, test", [("tests/data", True), ("a/test_b.py", True), ("conftest.py", True), ("pkg/b_test.py", True),
                                        ("pkg/testing/kit.py", False), ("pkg/latest.py", False), ("contests/a.py", False)])
def test_tests_are_told_by_their_path(path, test):
    assert bool(city.TEST.search(path)) == test


def test_skipping_goes_round_the_code_and_leaves_the_tests(data, tmp_path):
    progress = tmp_path / "game.json"
    names = [tools.next_piece(data, progress)["piece"]["name"] for _ in range(8)]
    assert names[0] == names[7] == "pkg/__init__.py" and "tests/test_core.py" not in names


def test_the_commands_play_it_in_few_words(data, tmp_path, capsys):
    page, progress = tmp_path / "city.html", tmp_path / "game.json"
    games.embed(games.TREE_TEMPLATE, data, page, variant="city")

    def run(*args):
        tools.main(["--progress", str(progress), *args])
        return capsys.readouterr().out

    held = run("--page", str(page), "next", "core.py").splitlines()
    assert held[:4] == ["Holding pkg/core.py", "  14 lines, 1 class, 4 functions.", "  Floors: Box with 2, first, last.", "Perhaps on:"]
    assert all(line.startswith("- demo_") for line in held[4:]) and len(held) == 8
    assert run("place", "inner") == "Not on demo_inner. The graph has this somewhere else: back toward the trunk from here. Still holding pkg/core.py.\n"
    hit = run("place", "engine", "--next").splitlines()
    assert hit[:2] == ["Placed on demo_engine. The graph has 4 more buildings here. 1 of 7 code files placed, 0 of 1 tests.", "Holding pkg/helpers.py"]
    assert run("place", "checks", "--anyway").startswith("Placed on demo_checks, as a move of yours. The graph has it on demo_engine.")
    assert run("state", "checks") == "2 of 7 code files placed, 0 of 1 tests. Nothing held.\ndemo_mission >\ndemo_checks\n  pkg/helpers.py\n"
    assert run("undo") == "Taken back: pkg/helpers.py is in hand again. 1 of 7 code files placed, 0 of 1 tests.\n"
    assert run("back") == "pkg/helpers.py is back in the pile.\n"
    for args, why in ((("next", "core.py"), "pkg/core.py is placed already, on demo_engine"), (("next", "inner"), "demo_inner is an idea, and only files are to place"),
                      (("place", "core.py", "--piece", "loose.py"), "pkg/core.py is a file: a building goes on an idea"), (("next", "shut"), "no idea or file matches")):
        with pytest.raises(SystemExit, match=why):
            run(*args)


def test_nothing_goes_on_a_building_or_out_of_one(data, tmp_path):
    with tools.opened(data, tmp_path / "game.json") as game:
        game.put("core", "engine")
        for piece, at in (("helpers", "core"), ("helpers", "first"), ("first", "checks"), ("inner", "core")):
            with pytest.raises(ValueError):
                game.put(piece, at)
    out = play(tmp_path, """held = "core"; attach("engine"); held = "helpers"; attach("first"); const said = message.text;
        return { said, ask, held, up: got(st), code: canMove(st, "first", "checks"), idea: canMove(st, "inner", "core"), building: canMove(st, "core", "checks") };""", data)["result"]
    assert out == dict(said="A building goes on an idea or a package, not on a file or on code in one. Press a branch.", ask=None, held="helpers", up=1, code=False, idea=False, building=True)


def test_page_and_python_agree(data, tmp_path):
    moves = [("place", "core", "inner"), ("place", "core", "engine"), ("anyway", "helpers", "checks"), ("place", "test_core", "mission"),
             ("move", "inner", "checks"), ("move", "core", "checks"), ("place", "conf", "engine"), ("place", "conf", "checks"), ("off", "core", None)]
    theirs = play(tmp_path, f"const MOVES = {json.dumps(moves)};" + PAGE_MOVE, data)
    assert list(theirs["saved"]) == ["city-review.v1"]
    progress = tmp_path / "game.json"
    for (what, p, q), page in zip(moves, theirs["result"], strict=True):
        with tools.opened(data, progress) as game:
            game.saved["held"] = None
            if what == "move":
                game.put(p, q)
            elif what == "off":
                game.write("v", game.mark(p), None)
        if what in ("place", "anyway"):
            said = tools.place(data, progress, q, p, anyway=what == "anyway")
            assert page["said"].startswith(said["hint"] if "hint" in said else "Placed"), (what, p, q)
        saved = json.loads(progress.read_text())
        with tools.opened(data, progress) as game:
            assert dict(at=game.at, grown=game.grown(), pile=game.pile()) == {k: page[k] for k in ("at", "grown", "pile")}
            assert all(saved[bag].get(game.key, {}) == page[bag] for bag in "vmw")


def test_the_page_picks_up_in_the_same_order_and_takes_back(data, tmp_path):
    out = play(tmp_path, """const order = [], name = p => fileOf(N[p]).slice(5); let first;
        while (left(st)) { held = nextUp(); order.push(name(held)); attach(st.par.get(held)[0]); if (!first) { const p = last; takeBack(); first = [held === p, got(st)]; attach(st.par.get(held)[0]); } }
        return { order, first, shares: shares(), city: isCity() };""", data)["result"]
    assert out["order"] == ["pkg/__init__.py", "pkg/core.py", "pkg/helpers.py", "pkg/lonely.py", "pkg/loose.py", "conf", "pkg/page.html", "tests/test_core.py"]
    assert out["first"] == [True, 0] and out["shares"] == [[7, 7], [1, 1]] and out["city"] is True


def test_a_file_with_many_functions_is_drawn_no_higher_than_the_page_allows(tmp_path):
    (tmp_path / "demo").mkdir()
    (tmp_path / "demo/many.py").write_text("".join(f"def f{i}():\n    pass\n" for i in range(200)))
    nodes = {"root": _idea("how graph", "mission"), "mission": _idea("demo_mission", "idea"), "idea": _idea("demo_idea", "many"), "many": _code("many.py")}
    nodes |= {f"f{i}": _code("many.py", f"f{i}") for i in range(200)}
    nodes["root"]["path"] = None
    data = city.build_city_data(dict(root="root", nodes=nodes), [tmp_path / "demo"])
    floors, windows = play(tmp_path, "const b = cityScene(st).L.buildings[0]; return [new Set(b.windows.map(w => w.y)).size, b.windows.length];", data)["result"]
    assert floors <= 24 and windows == 200


def test_the_other_starts_and_their_progress_stay_as_they_are(data, tmp_path):
    how = _how()
    for name in ("lonely", "ring_a", "ring_b"):
        del how["nodes"][name]
    (tmp_path / "how.json").write_text(json.dumps(how))
    games.main([str(tmp_path / "out"), str(tmp_path / "how.json"), str(tmp_path / "demo")])
    ground, bare = ((tmp_path / "out" / file).read_text() for file in ("index.html", city.FILE))
    assert "<title>Tree builder</title>" in ground and "<title>City review</title>" in bare
    assert all(f'href="{city.FILE}"' in (tmp_path / "out" / file).read_text() for file in ("index.html", "review.html"))
    assert '<span aria-current="page">The bare city</span>' in bare and "<!--ONLY" not in bare and "<!--NOT" not in bare
    first = tools.read_page(tmp_path / "out/index.html")
    assert "city" not in first and first == json.loads(json.dumps(games.build_tree_data(how, [tmp_path / "demo"])))
    progress = tmp_path / "game.json"  # one progress file for both would still keep them apart
    tools.place(first, progress, "demo engine", "core")
    with tools.opened(data, progress) as game:
        assert game.grown() == 0
        game.put("core", "checks")
    with tools.opened(first, progress) as game:
        assert game.at["core"] == "engine"


def test_the_served_page_takes_only_places_on_ideas(data, tmp_path):
    page, progress = tmp_path / "city.html", tmp_path / "game.json"
    games.embed(games.TREE_TEMPLATE, data, page, variant="city")
    mark = lambda p: f"{p}#{data['nodes'][p]['h']}"
    got = follow.snapshot(page, progress, dict(v={"demo~city": {mark("core"): {"a": "engine"}, mark("helpers"): {"a": "core"}}}, held="lonely"))
    assert got["saved"]["v"] == {"demo~city": {mark("core"): {"a": "engine"}}} and got["saved"]["held"] == "lonely"


def _packages(tmp_path) -> dict:
    """Packages in the place of ideas: ``kit`` has code and things below it, two are named ``deep``, one has nothing below it, and an idea names a file."""
    how = _how()
    nodes = how["nodes"]
    package = lambda path, *children: _code(f"{path}/__init__.py", "", *children, question=f"What is in {path}?")
    nodes["engine"]["children"] += ["kit", "bare"]
    nodes["checks"]["children"] += ["tests_deep", "named"]
    nodes |= {"kit": package("kit", "setup", "deep"), "setup": _code("kit/__init__.py", "setup", "tool"), "tool": _code("kit/tool.py", "", "turn"), "turn": _code("kit/tool.py", "turn"),
              "deep": package("kit/deep", "under"), "under": _idea("demo_under", "low"), "low": _code("kit/deep/low.py"),
              "bare": package("bare"), "tests_deep": package("tests/deep", "test_low"), "test_low": _code("tests/deep/test_low.py"),
              "named": dict(_idea("demo_named"), location="pkg/__init__.py")}
    for i in ("kit", "deep", "bare", "tests_deep", "tool", "low", "test_low"):
        path = tmp_path / nodes[i]["location"]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("def setup():\n    pass\n" if i == "kit" else "")
    return city.build_city_data(how, [tmp_path / "demo"])


def test_a_package_that_holds_others_stands_as_a_branch_and_loses_no_code(data, tmp_path):
    packed = _packages(tmp_path)
    on, nodes, view = _on(packed), packed["nodes"], packed["repos"][0]
    stands, pile = {*view["first"], *view["stands"]}, [b for b in view["branches"] if b not in {*view["first"], *view["stands"]}]
    assert {i: (nodes[i]["n"], nodes[i]["k"], on[i]) for i in ("kit", "deep", "tests_deep", "named")} == {
        "kit": ("kit/", "concept", ["engine"]), "deep": ("deep/", "concept", ["kit"]), "tests_deep": ("deep/", "concept", ["checks"]), "named": ("demo_named", "concept", ["checks"])}
    assert {"kit", "deep", "tests_deep", "named"} <= stands and on["tool"] == ["kit"] and on["under"] == ["deep"] and on["low"] == ["under"] and on["test_low"] == ["tests_deep"]
    assert "bare" in pile and "init" in pile and nodes["bare"]["k"] == "module"  # nothing below it, and no question of its own
    own = on["setup"][0]  # the building of the code in the package
    assert nodes[own]["k"] == "module" and on[own] == ["kit"] and own in stands and own not in pile
    code = {i for i, n in _how()["nodes"].items() if n["kind"] in ("function", "class")} | {"setup", "turn"}
    for i in code:
        while nodes[i]["k"] in ("function", "class"):
            i = on[i][0]
        assert nodes[i]["k"] in ("module", "file")
    assert all(nodes[i]["h"] == data["nodes"][i]["h"] for i in data["nodes"])  # so the progress on everything else holds
    assert "4 of them packages" not in city.city_counts(packed) and "3 of them packages, 10 code files and 2 test files to place" in city.city_counts(packed)


def test_a_package_is_named_by_its_folder_in_the_commands_and_on_the_page(tmp_path):
    packed, progress = _packages(tmp_path), tmp_path / "game.json"
    with tools.opened(packed, progress) as game:
        assert [tools.handle(game, b) for b in ("kit", "deep", "tests_deep")] == ["kit/", "kit/deep/", "tests/deep/"]
        assert [tools.find(game, text, game.kids) for text in ("kit", "kit/deep", "tests/deep/")] == ["kit", "deep", "tests_deep"]
    assert tools.place(packed, progress, "kit/", "kit/tool.py")["right"]
    with pytest.raises(ValueError, match="stands from the start, on kit/"):
        tools.next_piece(packed, progress, "kit/__init__.py")
    out = play(tmp_path, """const own = st.kidsOf("kit").find(x => N[x].k === "module" && st.at.has(x)), say = x => { const l = label(x); return [l.title, l.sub, l.meta]; };
        held = "tool"; attach("kit"); return [say("kit"), say("named"), say(own), onTree("tool"), isBuilding("kit"), isBuilding(own)];""", packed)["result"]
    assert out == [["kit/", "What is in kit?", "package demo/kit"], ["demo_named", "How is demo_named done?", ""],
                   ["kit/__init__.py", "", "demo/kit/__init__.py"], True, False, True]
