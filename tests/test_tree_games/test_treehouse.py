"""Tests for emc2p/tree_games/build.py, on a small hand-made how tree and a temporary repository:
the treehouse builder's data first, then the tree builder's.

Components
----------
- how: How is the page data of the treehouse builder and the tree builder checked?
- how_parent: emc2p.tree_games.build.build_data
"""

import importlib.util
import json
import re
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "emc2p" / "tree_games" / "build.py"
_spec = importlib.util.spec_from_file_location("build_treehouse", SCRIPT)
treehouse = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(treehouse)


def _node(name, kind="concept", children=(), location=None, path=None, question=None, **extra):
    return dict(name=name, kind=kind, question=question or f"How is {name} done?", description=f"About {name}.",
                location=location, path=path or f"demo/docs/how.yaml:{name}", children=list(children), **extra)


def _how():
    """A mission with two branches. ``core`` hangs under ``engine``; ``helpers`` hangs under ``core``
    (module under module) inside a concept group; ``shared`` hangs under both branches; ``run`` is a
    function recorded straight under a concept, outside the module that defines the function."""
    nodes = {
        "root": _node("how graph", children=["mission", "other_mission"], path=None),
        "mission": _node("demo_mission", children=["engine", "checks"]),
        "other_mission": _node("other_mission", children=["other_mod"], path="other/docs/how.yaml:other_mission"),
        "other_mod": _node("thing", "module", location="other/thing.py", path="other/thing.py:other.thing"),
        "engine": _node("demo_engine", children=["core", "shared", "run", "page"]),
        "checks": _node("demo_checks", children=["test_core", "shared"]),
        "page": _node("demo_page", "file", location="static/page.html"),
        "run": _node("run", "function", location="demo/pkg/core.py::run", path="demo/pkg/core.py:demo.pkg.core.run"),
        "core": _node("core", "module", ["core_fn", "core_group"], "demo/pkg/core.py", "demo/pkg/core.py:demo.pkg.core",
                      source_url="https://example.org/core.py"),
        "core_fn": _node("load", "function", location="demo/pkg/core.py::load", path="demo/pkg/core.py:demo.pkg.core.load"),
        "core_group": _node("demo_core_group", children=["helpers"]),
        "helpers": _node("helpers", "module", [], "demo/pkg/helpers.py", "demo/pkg/helpers.py:demo.pkg.helpers"),
        "shared": _node("shared", "module", [], "demo/pkg/shared.py", "demo/pkg/shared.py:demo.pkg.shared"),
        "test_core": _node("test_core", "module", [], "demo/tests/test_core.py", "demo/tests/test_core.py:demo.tests.test_core"),
    }
    nodes["root"]["path"] = None  # the joined tree's root belongs to no repository
    return {"root": "root", "nodes": nodes}


FILES = {
    "pkg/core.py": "import os\n\n\ndef load():\n    return os.getcwd()\n",
    "pkg/helpers.py": "x = 1\n",
    "pkg/shared.py": "y = 2\nz = 3\n",
    "tests/test_core.py": "def test_core():\n    assert True\n",
}


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "demo"
    for rel, text in FILES.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text)
    return root


def _by_file(data):
    return {p["file"]: p for p in data["pieces"]}


def test_silhouette_is_line_count_and_widest_line_per_slice(tmp_path):
    f = tmp_path / "a.py"
    f.write_text("ab\n\tcd  \n" + "x\n" * 200)
    lines, shape = treehouse.silhouette(f)
    assert lines == 202
    assert len(shape) <= treehouse.SLICES
    assert shape[0] == 6  # the tab counts as four columns, trailing spaces as none


def test_every_module_of_the_repository_is_a_piece(repo):
    pieces = _by_file(treehouse.build_data(_how(), [repo]))
    assert set(pieces) == {"demo/pkg/core.py", "demo/pkg/helpers.py", "demo/pkg/shared.py", "demo/tests/test_core.py"}
    core = pieces["demo/pkg/core.py"]
    assert core["lines"] == 5 and core["repo"] == "demo" and core["shape"] == [9, 0, 0, 11, 22]
    assert core["question"] == "How is core done?" and core["description"] == "About core."
    assert core["url"] == "https://example.org/core.py"
    assert "url" not in pieces["demo/pkg/helpers.py"]


def test_descriptions_are_cut_to_a_short_first_paragraph(repo):
    how = _how()
    how["nodes"]["core"]["description"] = "What core\nis for.\n\nUsage notes nobody needs on a sign."
    how["nodes"]["engine"]["description"] = "word " * 400
    data = treehouse.build_data(how, [repo])
    assert _by_file(data)["demo/pkg/core.py"]["description"] == "What core is for."
    assert len(data["nodes"]["engine"]["description"]) <= treehouse.MAX_TEXT + 2
    assert data["nodes"]["engine"]["description"].endswith(" …")


def test_a_module_whose_file_is_missing_is_not_a_piece(repo):
    (repo / "pkg/helpers.py").unlink()
    assert "demo/pkg/helpers.py" not in _by_file(treehouse.build_data(_how(), [repo]))


def test_board_drops_pieces_and_everything_beneath_them(repo):
    board = treehouse.build_data(_how(), [repo])["nodes"]
    # other_mod is another repository's module, so not a piece: stays, as a house already built.
    assert set(board) == {"root", "mission", "other_mission", "other_mod", "engine", "checks", "page"}
    assert board["engine"]["children"] == ["page"]
    assert board["checks"]["children"] == []
    assert board["engine"] == dict(name="demo_engine", kind="concept", question="How is demo_engine done?",
                                   description="About demo_engine.", children=["page"], repo="demo")
    assert board["page"]["location"] == "static/page.html"


def test_correct_spots_are_the_recorded_parents(repo):
    pieces = _by_file(treehouse.build_data(_how(), [repo]))
    assert pieces["demo/pkg/core.py"]["spots"] == ["engine"]
    assert pieces["demo/tests/test_core.py"]["spots"] == ["checks"]


def test_a_module_under_a_module_belongs_on_the_nearest_kept_ancestor(repo):
    assert _by_file(treehouse.build_data(_how(), [repo]))["demo/pkg/helpers.py"]["spots"] == ["engine"]


def test_a_module_with_several_parents_has_several_spots(repo):
    assert sorted(_by_file(treehouse.build_data(_how(), [repo]))["demo/pkg/shared.py"]["spots"]) == ["checks", "engine"]


def test_each_repository_starts_at_its_own_mission(repo):
    data = treehouse.build_data(_how(), [repo])
    assert data["repos"] == [dict(name="demo", root="mission", extra=[])]


def test_spots_outside_the_repository_stay_reachable(repo):
    how = _how()
    how["nodes"]["other_mission"]["children"].append("shared")
    data = treehouse.build_data(how, [repo])
    assert data["repos"][0]["root"] == "root"
    assert set(data["repos"][0]["extra"]) == {"root", "other_mission"}


def _git(repo, *args):
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.org",
                    "-c", "commit.gpgsign=false", *args], check=True, capture_output=True)


def test_changed_limits_pieces_and_keeps_the_rest_built(repo):
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "--no-verify", "-m", "start")
    _git(repo, "tag", "base")
    (repo / "pkg/helpers.py").write_text("x = 2\n")
    _git(repo, "commit", "-q", "--no-verify", "-am", "change helpers")
    (repo / "pkg/shared.py").write_text("y = 5\n")  # not committed, still a change
    assert treehouse.changed_files(repo, "base") == {"pkg/helpers.py", "pkg/shared.py"}

    data = treehouse.build_data(_how(), [repo], changed="base")
    pieces = _by_file(data)
    assert set(pieces) == {"demo/pkg/helpers.py", "demo/pkg/shared.py"}
    # core is no piece now, so helpers' own parent group is still on the board.
    assert pieces["demo/pkg/helpers.py"]["spots"] == ["core_group"]
    board = data["nodes"]
    assert board["core"]["kind"] == "module" and board["core"]["shape"] == [9, 0, 0, 11, 22] and board["core"]["lines"] == 5
    assert board["core"]["children"] == ["core_group"]  # the function beneath holds nothing, so goes
    assert "run" not in board and "core_fn" not in board


def test_page_embeds_the_data_as_valid_json(repo, tmp_path):
    how = _how()
    how["nodes"]["core"]["description"] = "Ends a </script> early & <b>bold</b>."
    how_path, out = tmp_path / "how.json", tmp_path / "out" / "index.html"
    how_path.write_text(json.dumps(how))
    out.parent.mkdir()
    treehouse.main([str(out), str(how_path), str(repo)])
    page = out.read_text()
    assert page.startswith("<!DOCTYPE html>") and "/*DATA*/" not in page
    blocks = re.findall(r'<script type="application/json" id="data">(.*?)</script>', page, re.S)
    assert len(blocks) == 1
    data = json.loads(blocks[0])
    assert data == json.loads(json.dumps(treehouse.build_data(how, [repo])))
    assert _by_file(data)["demo/pkg/core.py"]["description"] == "Ends a </script> early & <b>bold</b>."


def test_a_piece_gets_a_new_hash_when_its_file_changes(repo):
    before = _by_file(treehouse.build_data(_how(), [repo]))["demo/pkg/core.py"]["hash"]
    (repo / "pkg/core.py").write_text(FILES["pkg/core.py"] + "\n\ndef more():\n    return 1\n")
    assert _by_file(treehouse.build_data(_how(), [repo]))["demo/pkg/core.py"]["hash"] != before


# ---- the tree builder: every node below a mission's children is a branch to grow back ----

def _tree_how():
    """The tree above, with what the tree builder has to cope with: the other repository's mission
    hanging inside this one, a candidate without a question, and a variable stand-in."""
    how = _how()
    nodes = how["nodes"]
    nodes["checks"]["children"] += ["other_mission", "option"]
    nodes["option"] = _node("demo_option", children=["const"])
    nodes["option"]["question"] = None
    nodes["const"] = _node("demo__LIMIT", "variable", location="pkg/core.py::LIMIT")
    nodes["const"]["question"] = None
    nodes["core_fn"]["source_url"] = "https://example.org/demo/blob/abc123/pkg/core.py#L4"
    return how


def _tree(how=None, repos=("demo",)):
    return treehouse.build_tree_data(how or _tree_how(), [Path(r) for r in repos])


def _view(data, repo="demo"):
    return next(v for v in data["repos"] if v["name"] == repo)


def _pile(data, repo="demo"):
    view = _view(data, repo)
    return [b for b in view["branches"] if b not in view["first"]]


def test_tree_starts_with_the_mission_and_its_children():
    view = _tree()["repos"][0]
    assert set(view) == {"name", "root", "stop", "first", "branches"}
    assert (view["name"], view["root"]) == ("demo", "mission")
    assert view["first"] == ["engine", "checks"] and set(view["first"]) < set(view["branches"])  # they stand, in the graph's order


def test_one_pile_holds_everything_below_the_missions_children_down_to_functions():
    data = _tree()
    assert _pile(data) == sorted(["core", "core_fn", "core_group", "helpers", "shared", "run", "page", "test_core", "other_mission", "option", "const"])
    assert _view(data)["branches"] == sorted(_pile(data) + ["engine", "checks"])
    assert "mission" not in _view(data)["branches"]


def test_a_build_can_hand_out_only_what_grows_below_one_branch():
    how = _tree_how()
    view = _view(treehouse.build_tree_data(how, [Path("demo")], "core"))
    below = set(treehouse.tree_branches(how["nodes"], "core", {"other_mission"}))
    assert view["only"] == "core" and below and "core" in view["stands"] and not below & set(view["stands"])
    assert set(view["branches"]) == below | set(view["stands"]) | set(view["first"])
    with pytest.raises(ValueError, match="named nowhere"):
        treehouse.build_tree_data(how, [Path("demo")], "nowhere")


def test_another_repositorys_mission_is_one_branch_and_not_expanded():
    data = _tree()
    assert "other_mission" in _pile(data)
    assert "other_mod" not in data["nodes"] and data["nodes"]["other_mission"]["c"] == []
    assert data["repos"][0]["stop"] == ["other_mission"]


def test_a_repositorys_own_mission_is_expanded_in_its_own_game():
    data = _tree(repos=("demo", "other"))
    assert [v["name"] for v in data["repos"]] == ["demo", "other"]
    other = _view(data, "other")
    assert (other["first"], other["branches"], other["stop"]) == (["other_mod"], ["other_mod"], [])
    assert data["nodes"]["other_mission"]["c"] == ["other_mod"]  # and "stop" keeps demo's game from going below


def test_a_repository_without_a_mission_gets_no_game():
    assert _tree(repos=("nowhere",))["repos"] == []


def test_a_node_with_several_parents_is_in_the_pile_once_and_a_child_of_each():
    data = _tree()
    assert _pile(data).count("shared") == 1
    assert "shared" in data["nodes"]["engine"]["c"] and "shared" in data["nodes"]["checks"]["c"]


def test_tree_nodes_are_packed_under_short_keys():
    data = _tree()
    nodes, files = data["nodes"], data["files"]
    assert nodes["engine"] == dict(n="demo_engine", k="concept", q="How is demo_engine done?", d="About demo_engine.",
                                   c=["core", "shared", "run", "page"], h=nodes["engine"]["h"], p=nodes["engine"]["p"])
    assert files[nodes["core"]["f"]] == "demo/pkg/core.py" and nodes["core"]["k"] == "module"
    assert files[nodes["core_fn"]["f"]] == "demo/pkg/core.py" and nodes["core_fn"]["n"] == "load"
    assert data["bases"][nodes["core_fn"]["u"][0]] + nodes["core_fn"]["u"][1] == "https://example.org/demo/blob/abc123/pkg/core.py#L4"
    assert "u" not in nodes["core"]  # a link that isn't to a commit's file is left out
    assert files[nodes["page"]["f"]] == "static/page.html"


def test_tree_nodes_keep_the_path_of_the_entity_to_copy():
    how = _tree_how()
    how["nodes"]["option"]["path"] = None
    data = _tree(how)
    nodes, files = data["nodes"], data["files"]
    path = lambda i: files[nodes[i]["p"][0]] + ":" + nodes[i]["p"][1]
    assert path("engine") == "demo/docs/how.yaml:demo_engine"
    assert path("core_fn") == "demo/pkg/core.py:demo.pkg.core.load"
    assert nodes["core_fn"]["p"][0] == nodes["core_fn"]["f"]  # one entry in the table of files serves both
    assert "p" not in nodes["option"]  # no path recorded: the page falls back on the name


def test_a_method_is_named_with_its_class():
    how = _tree_how()
    how["nodes"]["core_fn"]["location"] = "demo/pkg/core.py::Loader.load"
    assert _tree(how)["nodes"]["core_fn"]["n"] == "Loader.load"
    assert _tree(how)["nodes"]["const"]["n"] == "demo__LIMIT"  # a stand-in keeps its own name


def test_nodes_without_a_question_keep_name_and_description():
    nodes = _tree()["nodes"]
    assert "q" not in nodes["option"] and (nodes["option"]["n"], nodes["option"]["d"]) == ("demo_option", "About demo_option.")
    assert "q" not in nodes["const"] and nodes["const"]["k"] == "variable"


def test_buds_get_shorter_descriptions_than_branches():
    how = _tree_how()
    how["nodes"]["core_fn"]["description"] = how["nodes"]["engine"]["description"] = "word " * 400
    nodes = _tree(how)["nodes"]
    assert len(nodes["core_fn"]["d"]) <= treehouse.BUD_TEXT + 2 < len(nodes["engine"]["d"]) <= treehouse.BRANCH_TEXT + 2


def test_a_nodes_mark_changes_with_its_question_or_parents():
    before = _tree()["nodes"]
    how = _tree_how()
    how["nodes"]["core"]["question"] = "How is core done differently?"
    how["nodes"]["checks"]["children"].remove("test_core")
    how["nodes"]["engine"]["children"].append("test_core")
    after = _tree(how)["nodes"]
    assert after["core"]["h"] != before["core"]["h"] and after["test_core"]["h"] != before["test_core"]["h"]
    assert after["helpers"]["h"] == before["helpers"]["h"]


def _embedded(page):
    blocks = re.findall(r'<script type="application/json" id="data">(.*?)</script>', page, re.S)
    assert len(blocks) == 1
    return json.loads(blocks[0])


def test_both_writes_pages_that_link_to_each_other(repo, tmp_path):
    how = _tree_how()
    how["nodes"]["option"]["description"] = "Ends a </script> early & <b>bold</b>."
    how_path, out = tmp_path / "how.json", tmp_path / "pages"
    how_path.write_text(json.dumps(how))
    treehouse.main(["--both", str(out), str(how_path), str(repo)])
    house, tree = (out / "treehouse.html").read_text(), (out / "index.html").read_text()  # the tree builder is the landing page
    assert "Tree builder" in tree and "Treehouse builder" in house
    for page, others in ((house, ("index.html", "review.html")), (tree, ("treehouse.html", "review.html"))):
        assert page.startswith("<!DOCTYPE html>") and "/*DATA*/" not in page and "<!--OTHER" not in page
        assert all(re.search(rf'<a [^>]*href="{other}"', page) for other in others)
    assert _embedded(house) == json.loads(json.dumps(treehouse.build_data(how, [repo])))
    data = _embedded(tree)
    assert data == treehouse.build_tree_data(how, [repo])
    assert data["nodes"]["option"]["d"] == "Ends a </script> early & <b>bold</b>."


def test_nothing_in_the_data_can_end_or_hide_the_end_of_the_script_element(repo, tmp_path):
    # "<!--" and then "<script" inside a script element make the parser pass over the next "</script>".
    text = "Opens <!-- and <script> and </script> and never closes."
    how = _tree_how()
    how["nodes"]["core"]["description"] = how["nodes"]["option"]["description"] = text
    how_path, out = tmp_path / "how.json", tmp_path / "pages"
    how_path.write_text(json.dumps(how))
    treehouse.main(["--both", str(out), str(how_path), str(repo)])
    for name in treehouse.PAGES:
        page = (out / name).read_text()
        start = page.index('<script type="application/json" id="data">') + len('<script type="application/json" id="data">')
        block = page[start:page.index("\n", start)]  # the data is one line of the page
        assert block.endswith("</script>") and text not in block
        block = block[:-len("</script>")]
        assert "<" not in block  # not even "<head>": a page inside the page
        assert text in json.dumps(json.loads(block), ensure_ascii=False)  # and what was put in comes out whole


def test_a_page_written_alone_has_no_link_to_a_neighbour(repo, tmp_path):
    how_path, out = tmp_path / "how.json", tmp_path / "alone.html"
    how_path.write_text(json.dumps(_how()))
    treehouse.main([str(out), str(how_path), str(repo)])
    assert not re.search(r'<a [^>]*href="[^"]*\.html"', re.sub(r"<!--.*?-->", "", out.read_text(), flags=re.S))


def test_the_tree_builders_page_meets_the_rules_for_a_published_page(tmp_path):
    treehouse.embed(treehouse.TREE_TEMPLATE, {}, tmp_path / "page.html")
    page = (tmp_path / "page.html").read_text()
    assert re.match(r'<!DOCTYPE html>\s*<html[^>]*>\s*<head>\s*<meta charset="utf-8">\s*<title>[^<]+</title>\s*'
                    r'<meta name="claude:search" content="[^"]{80,}">\s*<meta name="viewport"', page)
    assert not re.search(r'\b(alert|confirm|prompt)\(', page)
    assert not re.search(r'(src|href)="https?:', page) and "@import" not in page and "url(" not in page


def test_the_drawing_code_goes_in_where_a_template_asks(tmp_path):
    template, out = tmp_path / "t.html", tmp_path / "out.html"
    template.write_text('<script>/*LLW*/</script>\n<script type="application/json" id="data">/*DATA*/</script>\n')
    treehouse.embed(template, {"note": "/*LLW*/ in the data stays"}, out)
    page = out.read_text()
    code = page[len("<script>"):page.index("</script>")]
    assert "LLW" in code and "layout" in code and len(code) > 2000
    assert "</" not in code and "<!--" not in code  # nothing of the code ends the script element or hides its end
    assert code.replace("<\\/", "</") == treehouse.DRAWING.read_text()  # and the code is whole
    assert _embedded(page) == {"note": "/*LLW*/ in the data stays"}


def test_a_template_without_the_mark_gets_no_drawing_code(tmp_path):
    template, out = tmp_path / "t.html", tmp_path / "out.html"
    template.write_text('<p>plain</p><script type="application/json" id="data">/*DATA*/</script>')
    treehouse.embed(template, {"a": 1}, out)
    assert out.read_text() == '<p>plain</p><script type="application/json" id="data">{"a":1}</script>'


APOLLO = set("""172038 253a5e 3c5e8b 4f8fba 73bed3 a4dddb 19332d 25562e 468232 75a743 a8ca58 d0da91 4d2b32 7a4841 ad7757 c09473
    d7b594 e7d5b3 341c27 602c2c 884b2b be772b de9e41 e8c170 241527 411d31 752438 a53030 cf573c da863e 1e1d39 402751 7a367b a23e8c
    c65197 df84a5 090a14 10141f 151d28 202e37 394a50 577277 819796 a8b5b2 c7cfcc ebede9""".split())
APOLLO_RGB = {" ".join(str(int(h[i:i + 2], 16)) for i in (0, 2, 4)) for h in APOLLO}


def test_the_tree_builders_colours_are_all_of_the_apollo_palette():
    page = treehouse.TREE_TEMPLATE.read_text()
    style = page[page.index("<style>"):page.index("</style>")]
    assert set(re.findall(r"#([0-9a-fA-F]{6})\b", style)) <= APOLLO and not re.search(r"#[0-9a-fA-F]{3}\b(?![0-9a-fA-F])", style)
    assert set(re.findall(r"rgb\((\d+ \d+ \d+)", page)) <= APOLLO_RGB
    assert "color-mix" not in page and not re.search(r":\s*(white|black)\b", style)


def test_the_tree_builder_scores_nothing_and_keeps_the_players_changes():
    page = treehouse.TREE_TEMPLATE.read_text()
    assert not re.search(r"first try|\bmiss(es|ed)?\b|not earned", page, flags=re.I)
    for said in ("I'd grow it here", "Show me", "Transplanted", "waiting on a transplant", "Rerender", "Copy all", "Your changes", "Flag this"):
        assert said in page
    assert "wrong spot" not in page + treehouse.TEMPLATE.read_text()  # a flag gives no reason of its own: its note does
    for key in ("tree-builder.v1", "review-builder.v1", "tree-games.settings.v1", "shuffle", "hideNames", "mathHints", "trunkDown"):
        assert key in page


def test_a_wide_window_keeps_the_drawing_and_the_pile_in_a_column_of_their_own():
    page = treehouse.TREE_TEMPLATE.read_text()
    side = page[page.index('<div class="side" id="side">'):page.index('<script type="application/json" id="data">')]
    assert side.index('id="dock"') < side.index('id="pile"')  # the drawing stands above the pile
    assert page.index('<main id="scene"') < page.index('id="side"')  # and in the page the rows still come first
    assert re.search(r"@media \(min-width: 980px\) \{[^@]*\.side \{[^}]*position: sticky", page)


def test_what_the_graph_changes_under_the_player_is_set_aside_and_never_dropped():
    page = treehouse.TREE_TEMPLATE.read_text()
    for said in ("Set aside, because the graph changed there", "Dismiss", "set aside"):
        assert said in page
    assert "dropped" not in page  # no count of what was lost: nothing is
    code = page[page.index("function makeState"):page.index("function restore(")]
    assert code.count("setAside(") == 3 and "delete bag[key][k]" in code  # a move, and a flag, wording or move of a branch that stood
    load = page[page.index("let saved ="):page.index("function save()")]
    assert all(f"{field}: bag(s.{field})" in load for field in ("limb", "f", "e", "m", "seed", "w", "x"))  # what was saved before loads as it is
    assert "function save() { snap(); try {" in page  # what the graph says is kept with each change, whenever anything is saved


def test_a_repository_is_one_tree_with_a_focus_and_no_view_of_big_branches():
    page = treehouse.TREE_TEMPLATE.read_text()
    for gone in ("data-limb", "pickLimb", "Back to the trunk", "Big branch", "big branches stand"):
        assert gone not in page
    for said in ('id="focus"', "Whole tree", "Start over in focus only", "∉ this tree", "elsewhere on the tree."):
        assert said in page
    assert not re.search(r"\bhang\b|\bhung\b|\bpieces?\b", re.sub(r"<(script|style)>.*?</\1>", "", page, flags=re.S))  # in what the player reads, a branch is grown


def test_progress_saved_per_big_branch_is_merged_and_kept():
    page = treehouse.TREE_TEMPLATE.read_text()
    merge = page[page.index("function mergeBigBranches"):page.index("// ---- state of the sitting")]
    assert all(f'"{field}"' in merge for field in ("v", "m", "e", "f", "w", "seed"))  # every bag that was kept per big branch
    assert "next.old = old; saved = next" in merge and "JSON.parse(JSON.stringify(saved))" in merge  # on a copy, and the old bags stay
    assert "try { mergeBigBranches(); } catch (e)" in page  # what is saved is left alone when the merge fails
